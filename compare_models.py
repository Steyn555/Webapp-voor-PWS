"""Vergelijk vijf voorspellingsmodellen eerlijk over 7, 14, 21 en 28 dagen.

Modellen:
1. Persistence (laatst waargenomen dag)
2. Zevendaags gemiddelde (gemiddelde van de laatste 7 dagen)
3. Seasonal naive (zelfde weekdag als vorige week, herhaald per week)
4. Damped trend (voortschrijdend gemiddelde + afgezwakte trend, afgestemd op validatie)
5. LSTM (PyTorch-model en gegevensverwerking conform train_lstm.py)

Voer vanuit de RNN-map uit:
    .\\.venv\\Scripts\\python.exe .\\compare_models.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Callable

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import MinMaxScaler
from torch import nn

from train_lstm import (
    BATCH_SIZE,
    DROPOUT,
    EPOCHS,
    HIDDEN_SIZE,
    LEARNING_RATE,
    NUM_LAYERS,
    OUTPUT_DIR,
    PATIENCE,
    RANDOM_SEED,
    SEQ_LENGTH,
    WEIGHT_DECAY,
    ProvinceLSTM,
    create_sequences,
    load_data,
    make_loader,
    make_weekday_features,
    set_seed,
)

HORIZONS = [7, 14, 21, 28]
DAMPING_GRID = [0.50, 0.70, 0.80, 0.85, 0.90, 0.95]
MA_WINDOW_GRID = [7, 14]


# -------------------- Statistisch / basismodellen --------------------
def persistence_forecast(history: np.ndarray, horizon: int) -> np.ndarray:
    """Herhaalt de laatste waargenomen dag voor alle toekomstige dagen."""
    last_day = np.maximum(history[-1], 0.0)
    return np.tile(last_day, (horizon, 1))


def moving_average_7_forecast(history: np.ndarray, horizon: int) -> np.ndarray:
    """Voorspelt voor alle dagen het gemiddelde van de laatste zeven dagen."""
    window = min(7, len(history))
    mean_7 = np.maximum(np.mean(history[-window:], axis=0), 0.0)
    return np.tile(mean_7, (horizon, 1))


def seasonal_naive_forecast(history: np.ndarray, horizon: int) -> np.ndarray:
    """Herhaalt per weekdag de waarde van zeven dagen eerder."""
    if len(history) < 7:
        return persistence_forecast(history, horizon)
    last_week = np.maximum(history[-7:], 0.0)
    indices = np.arange(horizon) % 7
    return last_week[indices]


def damped_trend_forecast(
    history: np.ndarray,
    horizon: int,
    ma_window: int = 7,
    damping: float = 0.85,
) -> np.ndarray:
    """Voortschrijdend gemiddelde plus een per dag afgezwakte trend."""
    if len(history) < 4:
        return persistence_forecast(history, horizon)

    effective_window = min(ma_window, len(history) // 2)
    ma_current = np.mean(history[-effective_window:], axis=0)
    ma_previous = np.mean(
        history[-2 * effective_window : -effective_window], axis=0
    )
    daily_trend = (ma_current - ma_previous) / float(effective_window)

    steps = np.arange(1, horizon + 1, dtype=np.float32)
    cumulative_damping = np.cumsum(damping ** steps)[:, np.newaxis]
    forecast = ma_current[np.newaxis, :] + daily_trend[np.newaxis, :] * cumulative_damping
    return np.maximum(forecast, 0.0)


# -------------------- LSTM training en multi-step rollouts --------------------
def train_lstm_on_train_split(
    combined_values: np.ndarray,
    scaled_values: np.ndarray,
    train_end: int,
    validation_end: int,
    num_provinces: int,
    device: torch.device,
) -> ProvinceLSTM:
    """Traint het LSTM exact zoals in train_lstm.py op [0, train_end)."""
    x_all, y_all, target_indices = create_sequences(
        combined_values, scaled_values, SEQ_LENGTH
    )
    train_mask = target_indices < train_end
    validation_mask = (target_indices >= train_end) & (target_indices < validation_end)

    x_train, y_train = x_all[train_mask], y_all[train_mask]
    x_val, y_val = x_all[validation_mask], y_all[validation_mask]

    if len(x_train) == 0 or len(x_val) == 0:
        raise ValueError("Train- of validatieset is leeg na maken van vensters.")

    train_loader = make_loader(x_train, y_train, shuffle=True)
    val_loader = make_loader(x_val, y_val, shuffle=False)

    model = ProvinceLSTM(
        input_size=combined_values.shape[1],
        output_size=num_provinces,
        hidden_size=HIDDEN_SIZE,
        num_layers=NUM_LAYERS,
        dropout=DROPOUT,
    ).to(device)

    loss_function = nn.HuberLoss(delta=0.05)
    optimizer = torch.optim.Adam(
        model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY
    )

    best_val_loss = float("inf")
    best_state = None
    epochs_without_improvement = 0

    for epoch in range(1, EPOCHS + 1):
        model.train()
        for batch_x, batch_y in train_loader:
            batch_x = batch_x.to(device)
            batch_y = batch_y.to(device)
            optimizer.zero_grad()
            loss = loss_function(model(batch_x), batch_y)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

        model.eval()
        val_losses = []
        with torch.no_grad():
            for batch_x, batch_y in val_loader:
                batch_x = batch_x.to(device)
                batch_y = batch_y.to(device)
                val_losses.append(loss_function(model(batch_x), batch_y).item())

        mean_val_loss = float(np.mean(val_losses))
        if mean_val_loss < best_val_loss:
            best_val_loss = mean_val_loss
            best_state = copy.deepcopy(model.state_dict())
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1

        if epoch == 1 or epoch % 20 == 0:
            print(f"  LSTM Epoch {epoch:03d}/{EPOCHS} | val loss: {mean_val_loss:.5f}")

        if epochs_without_improvement >= PATIENCE:
            print(f"  LSTM early stopping na epoch {epoch}.")
            break

    if best_state is None:
        raise RuntimeError("Geen geldige LSTM-modelstatus opgeslagen tijdens training.")
    model.load_state_dict(best_state)
    model.eval()
    return model


def lstm_autoregressive_backtest(
    model: ProvinceLSTM,
    scaler: MinMaxScaler,
    combined_values: np.ndarray,
    weekday_features: np.ndarray,
    origins: list[int],
    horizon: int,
    device: torch.device,
) -> np.ndarray:
    """Voorspelt voor alle startpunten tegelijk autoregressief horizon dagen vooruit.

    Voor startindex t0 gebruikt het model uitsluitend gegevens tot en met t0 - 1
    en voorspelt de dagen [t0, ..., t0 + horizon - 1].
    """
    windows = np.stack(
        [combined_values[t0 - SEQ_LENGTH : t0] for t0 in origins], axis=0
    ).astype(np.float32)

    num_origins = len(origins)
    num_provinces = scaler.n_features_in_
    scaled_forecasts = np.zeros((num_origins, horizon, num_provinces), dtype=np.float32)

    current_windows = windows.copy()
    with torch.no_grad():
        for step in range(horizon):
            input_tensor = torch.tensor(current_windows, dtype=torch.float32, device=device)
            next_scaled = model(input_tensor).cpu().numpy()
            next_scaled = np.maximum(next_scaled, 0.0)
            scaled_forecasts[:, step, :] = next_scaled

            # Voeg exacte toekomstige weekdagkenmerken toe (kalender, geen besmettingsdata).
            future_dow = np.stack(
                [weekday_features[t0 + step] for t0 in origins], axis=0
            ).astype(np.float32)
            next_step = np.concatenate([next_scaled, future_dow], axis=1)
            current_windows = np.concatenate(
                [current_windows[:, 1:, :], next_step[:, np.newaxis, :]], axis=1
            )

    flat_scaled = scaled_forecasts.reshape(-1, num_provinces)
    flat_log = scaler.inverse_transform(flat_scaled)
    flat_counts = np.maximum(np.expm1(flat_log), 0.0)
    return flat_counts.reshape(num_origins, horizon, num_provinces)


# -------------------- Backtesting en evaluatie --------------------
def run_statistical_backtest(
    raw_values: np.ndarray,
    origins: list[int],
    horizon: int,
    forecast_fn: Callable[[np.ndarray, int], np.ndarray],
) -> np.ndarray:
    predictions = [forecast_fn(raw_values[:t0], horizon) for t0 in origins]
    return np.stack(predictions, axis=0)


def collect_actual_windows(
    raw_values: np.ndarray, origins: list[int], horizon: int
) -> np.ndarray:
    return np.stack([raw_values[t0 : t0 + horizon] for t0 in origins], axis=0)


def compute_metrics(
    actual: np.ndarray, predicted: np.ndarray, provinces: list[str]
) -> dict:
    """Berekent MAE/RMSE per provincie, gemiddeld over provincies en voor Nederland."""
    diff = predicted - actual
    provincial_mae = float(np.mean(np.abs(diff)))
    provincial_rmse = float(np.sqrt(np.mean(diff ** 2)))

    actual_nl = actual.sum(axis=2)
    predicted_nl = predicted.sum(axis=2)
    diff_nl = predicted_nl - actual_nl
    national_mae = float(np.mean(np.abs(diff_nl)))
    national_rmse = float(np.sqrt(np.mean(diff_nl ** 2)))

    per_province = {}
    for idx, province in enumerate(provinces):
        p_diff = predicted[:, :, idx] - actual[:, :, idx]
        per_province[province] = {
            "MAE": float(np.mean(np.abs(p_diff))),
            "RMSE": float(np.sqrt(np.mean(p_diff ** 2))),
        }

    # Empirische validatie/test-foutmarge per vooruitkijkdag (geen statistisch betrouwbaarheidsinterval).
    abs_err_per_step = np.mean(np.abs(diff), axis=(0, 2))
    abs_err_nl_per_step = np.mean(np.abs(diff_nl), axis=0)

    return {
        "MAE": provincial_mae,
        "RMSE": provincial_rmse,
        "national_MAE": national_mae,
        "national_RMSE": national_rmse,
        "per_province": per_province,
        "empirical_mae_per_step_province_avg": [round(float(v), 2) for v in abs_err_per_step],
        "empirical_mae_per_step_national": [round(float(v), 2) for v in abs_err_nl_per_step],
        "empirical_p90_abs_error_province": round(float(np.percentile(np.abs(diff), 90)), 2),
    }


def tune_damped_trend(
    raw_values: np.ndarray,
    val_origins: list[int],
    horizon: int,
    provinces: list[str],
) -> tuple[int, float]:
    """Kiest venster en dempingsfactor uitsluitend op de validatieset."""
    val_actual = collect_actual_windows(raw_values, val_origins, horizon)
    best_mae = float("inf")
    best_params = (7, 0.85)

    for ma_window in MA_WINDOW_GRID:
        for damping in DAMPING_GRID:
            val_pred = run_statistical_backtest(
                raw_values,
                val_origins,
                horizon,
                lambda hist, h, w=ma_window, d=damping: damped_trend_forecast(hist, h, w, d),
            )
            mae = compute_metrics(val_actual, val_pred, provinces)["MAE"]
            if mae < best_mae:
                best_mae = mae
                best_params = (ma_window, damping)

    return best_params


# -------------------- Grafieken --------------------
def save_horizon_comparison_plot(test_df: pd.DataFrame) -> None:
    models = test_df["Model"].unique().tolist()
    horizons = sorted(test_df["Horizon_dagen"].unique().tolist())

    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    for model_name in models:
        sub = test_df[test_df["Model"] == model_name].sort_values("Horizon_dagen")
        axes[0].plot(sub["Horizon_dagen"], sub["MAE"], marker="o", label=model_name)
        axes[1].plot(sub["Horizon_dagen"], sub["RMSE"], marker="o", label=model_name)

    axes[0].set_title("Testfout per provincie (MAE) per termijn")
    axes[0].set_xlabel("Voorspellingstermijn (dagen)")
    axes[0].set_ylabel("MAE (gemelde gevallen/dag/provincie)")
    axes[0].set_xticks(horizons)
    axes[0].grid(True, alpha=0.3)
    axes[0].legend()

    axes[1].set_title("Testfout per provincie (RMSE) per termijn")
    axes[1].set_xlabel("Voorspellingstermijn (dagen)")
    axes[1].set_ylabel("RMSE (gemelde gevallen/dag/provincie)")
    axes[1].set_xticks(horizons)
    axes[1].grid(True, alpha=0.3)
    axes[1].legend()

    fig.suptitle("Onafhankelijke modelvergelijking op de testperiode")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "modelvergelijking_horizonten.png", dpi=150)
    plt.close(fig)


def save_national_backtest_examples(
    dates: pd.DatetimeIndex,
    test_examples: dict[int, dict],
) -> None:
    """Toont voor een test-startdatum de volledige voorspelling over 7, 14, 21 en 28 dagen."""
    fig, axes = plt.subplots(2, 2, figsize=(15, 9))
    axes = axes.flatten()

    for ax, horizon in zip(axes, HORIZONS):
        item = test_examples[horizon]
        origin = item["origin"]
        horizon_dates = dates[origin : origin + horizon]
        actual_nl = item["actual"].sum(axis=1)

        ax.plot(
            horizon_dates,
            actual_nl,
            label="Werkelijk Nederland",
            color="black",
            linewidth=2.2,
        )
        for model_name, pred_array in item["predictions"].items():
            style = "-" if model_name == item["selected_model"] else "--"
            alpha = 0.95 if model_name == item["selected_model"] else 0.70
            ax.plot(
                horizon_dates,
                pred_array.sum(axis=1),
                linestyle=style,
                alpha=alpha,
                label=model_name,
            )

        ax.set_title(
            f"Backtest {horizon} dagen (start {dates[origin].date()} | gekozen: {item['selected_model']})"
        )
        ax.set_ylabel("Meldingen Nederland")
        ax.grid(True, alpha=0.25)
        ax.tick_params(axis="x", labelrotation=25)
        ax.legend(fontsize=8)

    fig.suptitle("Zelfstandige vooruitblik zonder tussentijdse werkelijke invoer (testset)")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "backtest_voorbeelden_nederland.png", dpi=150)
    plt.close(fig)


def save_province_backtest_plot(
    dates: pd.DatetimeIndex,
    provinces: list[str],
    origin: int,
    actual: np.ndarray,
    selected_pred: np.ndarray,
    persistence_pred: np.ndarray,
    selected_model: str,
    horizon: int = 28,
) -> None:
    horizon_dates = dates[origin : origin + horizon]
    fig, axes = plt.subplots(3, 4, figsize=(18, 11), sharex=True)
    axes = axes.flatten()

    for idx, province in enumerate(provinces):
        ax = axes[idx]
        ax.plot(horizon_dates, actual[:, idx], label="Werkelijk", color="black", linewidth=1.6)
        ax.plot(horizon_dates, selected_pred[:, idx], label=selected_model, linewidth=1.5)
        ax.plot(
            horizon_dates,
            persistence_pred[:, idx],
            label="Persistence",
            linestyle=":",
            alpha=0.8,
        )
        ax.set_title(province)
        ax.grid(True, alpha=0.25)
        ax.tick_params(axis="x", labelrotation=25)

    axes[0].legend(fontsize=8)
    fig.suptitle(
        f"Provinciale backtest ({horizon} dagen vanaf {dates[origin].date()}): "
        f"{selected_model} vs. Werkelijk"
    )
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "backtest_provincies_28dagen.png", dpi=150)
    plt.close(fig)


# -------------------- Hoofdprogramma --------------------
def main() -> None:
    set_seed(RANDOM_SEED)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Rekenapparaat:", device)

    df, provinces = load_data()
    dates = df.index
    raw_values = df.to_numpy(dtype=np.float32)
    n_days = len(raw_values)

    # Strikt chronologische splitsing: 70% train, 15% validatie, 15% test.
    train_end = int(n_days * 0.70)
    validation_end = int(n_days * 0.85)

    print(
        f"\nChronologische verdeling:\n"
        f"  Train:     {dates[0].date()} t/m {dates[train_end - 1].date()} ({train_end} dagen)\n"
        f"  Validatie: {dates[train_end].date()} t/m {dates[validation_end - 1].date()} ({validation_end - train_end} dagen)\n"
        f"  Test:      {dates[validation_end].date()} t/m {dates[-1].date()} ({n_days - validation_end} dagen)"
    )

    # Schaler en transformatie uitsluitend op het trainingsdeel fitten.
    model_values = np.log1p(raw_values)
    scaler = MinMaxScaler()
    scaler.fit(model_values[:train_end])
    scaled_values = scaler.transform(model_values).astype(np.float32)
    weekday_features = make_weekday_features(dates)
    combined_values = np.hstack([scaled_values, weekday_features]).astype(np.float32)

    print("\nLSTM trainen op de trainingsperiode (early stopping op validatie)...")
    lstm_model = train_lstm_on_train_split(
        combined_values=combined_values,
        scaled_values=scaled_values,
        train_end=train_end,
        validation_end=validation_end,
        num_provinces=len(provinces),
        device=device,
    )

    # Bewaar het exacte LSTM-checkpoint dat in de vergelijking is geëvalueerd.
    torch.save(
        {
            "model_state_dict": lstm_model.state_dict(),
            "provinces": provinces,
            "input_size": combined_values.shape[1],
            "output_size": len(provinces),
            "sequence_length": SEQ_LENGTH,
            "hidden_size": HIDDEN_SIZE,
            "num_layers": NUM_LAYERS,
            "dropout": DROPOUT,
            "residual_connection": True,
            "weekday_features": True,
            "input_transform": "log1p",
        },
        OUTPUT_DIR / "compare_lstm_model.pth",
    )
    joblib.dump(scaler, OUTPUT_DIR / "compare_lstm_scaler.joblib")

    validation_rows = []
    test_rows = []
    per_province_rows = []
    selected_models: dict[str, dict] = {}
    test_examples: dict[int, dict] = {}
    province_28_example: dict | None = None

    for horizon in HORIZONS:
        val_origins = list(range(train_end, validation_end - horizon + 1))
        test_origins = list(range(validation_end, n_days - horizon + 1))

        if not val_origins or not test_origins:
            raise ValueError(f"Te weinig dagen voor backtest van {horizon} dagen.")

        # Tune Damped Trend uitsluitend op validatiedata.
        best_ma_window, best_damping = tune_damped_trend(
            raw_values, val_origins, horizon, provinces
        )

        model_specs: dict[str, Callable[[np.ndarray, int], np.ndarray]] = {
            "Persistence": persistence_forecast,
            "Zevendaags gemiddelde": moving_average_7_forecast,
            "Seasonal naive": seasonal_naive_forecast,
            "Damped trend": lambda hist, h, w=best_ma_window, d=best_damping: damped_trend_forecast(
                hist, h, w, d
            ),
        }

        val_actual = collect_actual_windows(raw_values, val_origins, horizon)
        test_actual = collect_actual_windows(raw_values, test_origins, horizon)

        val_metrics_by_model: dict[str, dict] = {}
        test_metrics_by_model: dict[str, dict] = {}
        test_preds_by_model: dict[str, np.ndarray] = {}

        for model_name, fn in model_specs.items():
            val_pred = run_statistical_backtest(raw_values, val_origins, horizon, fn)
            test_pred = run_statistical_backtest(raw_values, test_origins, horizon, fn)
            val_metrics_by_model[model_name] = compute_metrics(val_actual, val_pred, provinces)
            test_metrics_by_model[model_name] = compute_metrics(test_actual, test_pred, provinces)
            test_preds_by_model[model_name] = test_pred

        # LSTM multi-step autoregressief.
        lstm_val_pred = lstm_autoregressive_backtest(
            lstm_model, scaler, combined_values, weekday_features, val_origins, horizon, device
        )
        lstm_test_pred = lstm_autoregressive_backtest(
            lstm_model, scaler, combined_values, weekday_features, test_origins, horizon, device
        )
        val_metrics_by_model["LSTM"] = compute_metrics(val_actual, lstm_val_pred, provinces)
        test_metrics_by_model["LSTM"] = compute_metrics(test_actual, lstm_test_pred, provinces)
        test_preds_by_model["LSTM"] = lstm_test_pred

        # Kies het model met de laagste MAE op de validatieset.
        best_model_name = min(
            val_metrics_by_model.keys(),
            key=lambda name: val_metrics_by_model[name]["MAE"],
        )

        # Bewaar tabellen voor export.
        for model_name in val_metrics_by_model:
            vm = val_metrics_by_model[model_name]
            tm = test_metrics_by_model[model_name]
            validation_rows.append(
                {
                    "Model": model_name,
                    "Horizon_dagen": horizon,
                    "MAE": round(vm["MAE"], 2),
                    "RMSE": round(vm["RMSE"], 2),
                    "Nederland_MAE": round(vm["national_MAE"], 2),
                    "Nederland_RMSE": round(vm["national_RMSE"], 2),
                    "Geselecteerd": model_name == best_model_name,
                }
            )
            test_rows.append(
                {
                    "Model": model_name,
                    "Horizon_dagen": horizon,
                    "MAE": round(tm["MAE"], 2),
                    "RMSE": round(tm["RMSE"], 2),
                    "Nederland_MAE": round(tm["national_MAE"], 2),
                    "Nederland_RMSE": round(tm["national_RMSE"], 2),
                    "Geselecteerd": model_name == best_model_name,
                }
            )
            for prov, p_scores in tm["per_province"].items():
                per_province_rows.append(
                    {
                        "Horizon_dagen": horizon,
                        "Model": model_name,
                        "Provincie": prov,
                        "MAE": round(p_scores["MAE"], 2),
                        "RMSE": round(p_scores["RMSE"], 2),
                    }
                )

        # Controleer eerlijk of het gekozen model echt duidelijk beter is dan het op een na beste.
        sorted_test_maes = sorted(
            ((name, m["MAE"]) for name, m in test_metrics_by_model.items()),
            key=lambda item: item[1],
        )
        winner_test_mae = test_metrics_by_model[best_model_name]["MAE"]
        persistence_test_mae = test_metrics_by_model["Persistence"]["MAE"]
        rel_diff_vs_persistence = (
            (persistence_test_mae - winner_test_mae) / persistence_test_mae * 100.0
            if persistence_test_mae > 0
            else 0.0
        )

        selected_models[str(horizon)] = {
            "model": best_model_name,
            "selection_criterion": "laagste_validatie_MAE",
            "damped_trend_params": (
                {"ma_window": best_ma_window, "damping": best_damping}
                if best_model_name == "Damped trend"
                else None
            ),
            "all_damped_trend_tuned_params": {
                "ma_window": best_ma_window,
                "damping": best_damping,
            },
            "validation_metrics": {
                "MAE": round(val_metrics_by_model[best_model_name]["MAE"], 2),
                "RMSE": round(val_metrics_by_model[best_model_name]["RMSE"], 2),
                "national_MAE": round(val_metrics_by_model[best_model_name]["national_MAE"], 2),
                "national_RMSE": round(val_metrics_by_model[best_model_name]["national_RMSE"], 2),
                "empirical_mae_per_step_province_avg": val_metrics_by_model[best_model_name][
                    "empirical_mae_per_step_province_avg"
                ],
                "empirical_mae_per_step_national": val_metrics_by_model[best_model_name][
                    "empirical_mae_per_step_national"
                ],
                "empirical_p90_abs_error_province": val_metrics_by_model[best_model_name][
                    "empirical_p90_abs_error_province"
                ],
            },
            "test_metrics": {
                "MAE": round(test_metrics_by_model[best_model_name]["MAE"], 2),
                "RMSE": round(test_metrics_by_model[best_model_name]["RMSE"], 2),
                "national_MAE": round(test_metrics_by_model[best_model_name]["national_MAE"], 2),
                "national_RMSE": round(test_metrics_by_model[best_model_name]["national_RMSE"], 2),
                "per_province": {
                    prov: {
                        "MAE": round(vals["MAE"], 2),
                        "RMSE": round(vals["RMSE"], 2),
                    }
                    for prov, vals in test_metrics_by_model[best_model_name]["per_province"].items()
                },
            },
            "note_on_differences": (
                f"Verschil t.o.v. Persistence op testset: {rel_diff_vs_persistence:+.1f}%. "
                + (
                    "Geen enkel model steekt er duidelijk met grote marge bovenuit."
                    if abs(rel_diff_vs_persistence) < 5.0
                    else "Het geselecteerde model scoort merkbaar beter dan Persistence."
                )
            ),
            "test_top2": [
                {"model": n, "MAE": round(m, 2)} for n, m in sorted_test_maes[:2]
            ],
        }

        # Pak een representatief voorbeeld halverwege de testperiode voor grafieken.
        mid_idx = len(test_origins) // 2
        test_examples[horizon] = {
            "origin": test_origins[mid_idx],
            "actual": test_actual[mid_idx],
            "selected_model": best_model_name,
            "predictions": {
                name: preds[mid_idx] for name, preds in test_preds_by_model.items()
            },
        }
        if horizon == 28:
            province_28_example = {
                "origin": test_origins[mid_idx],
                "actual": test_actual[mid_idx],
                "selected_pred": test_preds_by_model[best_model_name][mid_idx],
                "persistence_pred": test_preds_by_model["Persistence"][mid_idx],
                "selected_model": best_model_name,
            }

    validation_df = pd.DataFrame(validation_rows)
    test_df = pd.DataFrame(test_rows)
    per_province_df = pd.DataFrame(per_province_rows)

    validation_df.to_csv(
        OUTPUT_DIR / "modelvergelijking_validatie.csv", index=False, encoding="utf-8-sig"
    )
    test_df.to_csv(
        OUTPUT_DIR / "modelvergelijking_test.csv", index=False, encoding="utf-8-sig"
    )
    per_province_df.to_csv(
        OUTPUT_DIR / "modelvergelijking_per_provincie.csv", index=False, encoding="utf-8-sig"
    )

    selection_payload = {
        "historical_data_from": dates[0].strftime("%Y-%m-%d"),
        "historical_data_until": dates[-1].strftime("%Y-%m-%d"),
        "total_days": int(n_days),
        "split": {
            "train_end_date": dates[train_end - 1].strftime("%Y-%m-%d"),
            "validation_end_date": dates[validation_end - 1].strftime("%Y-%m-%d"),
        },
        "horizons": selected_models,
    }
    with (OUTPUT_DIR / "modelselectie.json").open("w", encoding="utf-8") as f:
        json.dump(selection_payload, f, ensure_ascii=False, indent=2)

    save_horizon_comparison_plot(test_df)
    save_national_backtest_examples(dates, test_examples)
    if province_28_example is not None:
        save_province_backtest_plot(
            dates=dates,
            provinces=provinces,
            origin=province_28_example["origin"],
            actual=province_28_example["actual"],
            selected_pred=province_28_example["selected_pred"],
            persistence_pred=province_28_example["persistence_pred"],
            selected_model=province_28_example["selected_model"],
            horizon=28,
        )

    print("\n=== Testresultaten (onafhankelijke eindbeoordeling) ===")
    print(test_df.to_string(index=False))

    print("\n=== Automatische modelselectie (gekozen op validatie-MAE) ===")
    for h_str, info in selected_models.items():
        print(
            f"  Horizon {h_str:>2} dagen -> {info['model']:<22} | "
            f"Val MAE: {info['validation_metrics']['MAE']:.2f} | "
            f"Test MAE: {info['test_metrics']['MAE']:.2f} | "
            f"Test RMSE: {info['test_metrics']['RMSE']:.2f} | "
            f"{info['note_on_differences']}"
        )

    print("\nOpgeslagen bestanden in output/:")
    for name in [
        "modelvergelijking_validatie.csv",
        "modelvergelijking_test.csv",
        "modelvergelijking_per_provincie.csv",
        "modelselectie.json",
        "modelvergelijking_horizonten.png",
        "backtest_voorbeelden_nederland.png",
        "backtest_provincies_28dagen.png",
    ]:
        print(f"  - output/{name}")


if __name__ == "__main__":
    main()