"""Train een LSTM om dagelijkse COVID-19-meldingen per Nederlandse provincie te voorspellen.

Verwachte projectstructuur:
RNN/
    data/raw/COVID-19_aantallen_gemeente_per_dag.csv
    output/provincie_dagcijfers.csv
    prepare_data.py
    train_lstm.py

Voer vanuit de RNN-projectmap uit:
    .\\.venv\\Scripts\\python.exe .\\train_lstm.py

Let op: dit model voorspelt historische RIVM-meldingen, niet alle daadwerkelijke
besmettingen. De RIVM-dataset wordt sinds 1 april 2023 niet meer bijgewerkt.
"""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import MinMaxScaler
from torch import nn
from torch.utils.data import DataLoader, TensorDataset


# -------------------- Instellingen --------------------
PROJECT_DIR = Path(__file__).resolve().parent
DATA_FILE = PROJECT_DIR / "output" / "provincie_dagcijfers.csv"
OUTPUT_DIR = PROJECT_DIR / "output"

SEQ_LENGTH = 21          # Gebruik de afgelopen 21 dagen (3 weken) als invoer
FORECAST_DAYS = 7        # Voorspel 7 dagen vooruit
HIDDEN_SIZE = 32         # Compacter netwerk voorkomt overfitting op kleine dataset
NUM_LAYERS = 1
DROPOUT = 0.2            # Toegepast vóór de uitvoerlaag
BATCH_SIZE = 32
EPOCHS = 200
LEARNING_RATE = 0.001
WEIGHT_DECAY = 1e-4      # Lichte L2-regularisatie
PATIENCE = 25            # Stop als validatieverlies 25 epochs niet verbetert
RANDOM_SEED = 42


# -------------------- Herhaalbare resultaten --------------------
def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


# -------------------- Dataset inlezen --------------------
def load_data() -> tuple[pd.DataFrame, list[str]]:
    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Dataset niet gevonden: {DATA_FILE}\n"
            "Voer eerst prepare_data.py uit en controleer output/provincie_dagcijfers.csv."
        )

    df = pd.read_csv(DATA_FILE)
    if df.empty or len(df.columns) < 2:
        raise ValueError("De provinciale dataset is leeg of bevat geen provinciekolommen.")

    # De eerste kolom uit prepare_data.py bevat de datum (Date).
    date_column = df.columns[0]
    dates = pd.to_datetime(df[date_column], errors="coerce")
    df = df.drop(columns=[date_column])
    df.index = dates
    df.index.name = "Date"
    df = df.loc[~df.index.isna()].sort_index()

    # Zet de waarden om naar getallen en behandel ontbrekende meldingen als 0.
    df = df.apply(pd.to_numeric, errors="coerce").fillna(0)
    df = df.clip(lower=0)

    # Maak de dagelijkse tijdreeks compleet.
    if df.empty:
        raise ValueError("Er zijn geen geldige datums in de dataset gevonden.")
    all_dates = pd.date_range(df.index.min(), df.index.max(), freq="D")
    df = df.groupby(level=0).sum()
    df = df.reindex(all_dates, fill_value=0)
    df.index.name = "Date"

    province_columns = df.columns.astype(str).tolist()
    if len(province_columns) != 12:
        raise ValueError(
            f"Er zijn {len(province_columns)} provinciekolommen gevonden in plaats van 12.\n"
            f"Gevonden kolommen: {province_columns}\n"
            "Controleer de uitvoer van prepare_data.py voordat je verdergaat."
        )

    if len(df) <= SEQ_LENGTH + 30:
        raise ValueError("Er zijn te weinig dagelijkse gegevens om dit model te trainen.")

    print(f"Dataset geladen: {len(df)} dagen en {len(province_columns)} provincies.")
    print("Provincies:", ", ".join(province_columns))
    print(f"Periode: {df.index.min().date()} t/m {df.index.max().date()}")
    return df, province_columns


# -------------------- Features en reeksen maken --------------------
def make_weekday_features(dates: pd.DatetimeIndex) -> np.ndarray:
    """Zet de dag van de week om in cyclische sin/cos-kenmerken."""
    day_of_week = dates.dayofweek.to_numpy()
    return np.column_stack(
        [
            np.sin(2.0 * np.pi * day_of_week / 7.0),
            np.cos(2.0 * np.pi * day_of_week / 7.0),
        ]
    ).astype(np.float32)


def create_sequences(
    features: np.ndarray, targets: np.ndarray, sequence_length: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    xs, ys, target_indices = [], [], []
    for target_index in range(sequence_length, len(features)):
        xs.append(features[target_index - sequence_length:target_index])
        ys.append(targets[target_index])
        target_indices.append(target_index)
    return np.asarray(xs), np.asarray(ys), np.asarray(target_indices)


# -------------------- LSTM-model --------------------
class ProvinceLSTM(nn.Module):
    def __init__(
        self,
        input_size: int,
        output_size: int,
        hidden_size: int = HIDDEN_SIZE,
        num_layers: int = NUM_LAYERS,
        dropout: float = DROPOUT,
    ) -> None:
        super().__init__()
        self.output_size = output_size
        self.lstm = nn.LSTM(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.head_dropout = nn.Dropout(dropout)
        self.output_layer = nn.Linear(hidden_size, output_size)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        sequence_output, _ = self.lstm(x)
        last_output = self.head_dropout(sequence_output[:, -1, :])
        # Residual-verbinding: voorspel de dagelijkse verandering t.o.v. de laatste dag.
        last_known = x[:, -1, :self.output_size]
        return last_known + self.output_layer(last_output)


def make_loader(x: np.ndarray, y: np.ndarray, shuffle: bool) -> DataLoader:
    dataset = TensorDataset(
        torch.tensor(x, dtype=torch.float32),
        torch.tensor(y, dtype=torch.float32),
    )
    return DataLoader(dataset, batch_size=BATCH_SIZE, shuffle=shuffle)


def predict(model: nn.Module, x: np.ndarray, device: torch.device) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        tensor = torch.tensor(x, dtype=torch.float32, device=device)
        return model(tensor).cpu().numpy()


# -------------------- Evaluatie en grafieken --------------------
def calculate_metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    difference = predicted - actual
    return {
        "MAE": float(np.mean(np.abs(difference))),
        "RMSE": float(np.sqrt(np.mean(difference ** 2))),
    }


def save_test_results(
    dates: pd.DatetimeIndex,
    provinces: list[str],
    actual: np.ndarray,
    predicted: np.ndarray,
    baseline: np.ndarray,
) -> None:
    result = pd.DataFrame({"Date": dates})
    for i, province in enumerate(provinces):
        result[f"{province}_werkelijk"] = actual[:, i]
        result[f"{province}_lstm"] = predicted[:, i]
        result[f"{province}_laatste_dag"] = baseline[:, i]
    result.to_csv(OUTPUT_DIR / "testvoorspellingen.csv", index=False, encoding="utf-8-sig")

    # Eén overzichtsgrafiek met alle provincies.
    fig, axes = plt.subplots(3, 4, figsize=(18, 11), sharex=True)
    axes = axes.flatten()
    for i, province in enumerate(provinces):
        ax = axes[i]
        ax.plot(dates, actual[:, i], label="Werkelijk", linewidth=1.2)
        ax.plot(dates, predicted[:, i], label="LSTM", linewidth=1.2)
        ax.set_title(province)
        ax.grid(True, alpha=0.25)
        ax.tick_params(axis="x", labelrotation=25)
    axes[0].legend()
    fig.suptitle("Testperiode: werkelijke en voorspelde meldingen per provincie")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "testresultaten_provincies.png", dpi=150)
    plt.close(fig)

    # Nationale totalen (optelsom van de 12 provincies).
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.plot(dates, actual.sum(axis=1), label="Werkelijk Nederland")
    ax.plot(dates, predicted.sum(axis=1), label="LSTM Nederland")
    ax.plot(dates, baseline.sum(axis=1), label="Eenvoudige basisvoorspelling", alpha=0.8)
    ax.set_title("Testperiode: dagelijkse meldingen in heel Nederland")
    ax.set_xlabel("Datum")
    ax.set_ylabel("Gemelde positieve tests")
    ax.legend()
    ax.grid(True, alpha=0.25)
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "testresultaten_nederland.png", dpi=150)
    plt.close(fig)


# -------------------- Hoofdprogramma --------------------
def main() -> None:
    set_seed(RANDOM_SEED)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Rekenapparaat:", device)

    df, provinces = load_data()
    raw_values = df.to_numpy(dtype=np.float32)

    # Logaritmische transformatie: dempt grote pieken en maakt relatieve
    # veranderingen (zoals weekdagpatronen) vergelijkbaar bij hoge en lage aantallen.
    model_values = np.log1p(raw_values)

    # Chronologische verdeling: 70% trainen, 15% valideren, 15% testen.
    train_end = int(len(model_values) * 0.70)
    validation_end = int(len(model_values) * 0.85)

    # Fit de scaler uitsluitend op het trainingsdeel om datalekken te voorkomen.
    scaler = MinMaxScaler()
    scaler.fit(model_values[:train_end])
    scaled_values = scaler.transform(model_values).astype(np.float32)

    dates = df.index
    weekday_features = make_weekday_features(dates)
    combined_values = np.hstack([scaled_values, weekday_features]).astype(np.float32)

    x_all, y_all, target_indices = create_sequences(
        combined_values, scaled_values, SEQ_LENGTH
    )
    train_mask = target_indices < train_end
    validation_mask = (target_indices >= train_end) & (target_indices < validation_end)
    test_mask = target_indices >= validation_end

    x_train, y_train = x_all[train_mask], y_all[train_mask]
    x_validation, y_validation = x_all[validation_mask], y_all[validation_mask]
    x_test, y_test = x_all[test_mask], y_all[test_mask]
    test_dates = dates[target_indices[test_mask]]

    if min(len(x_train), len(x_validation), len(x_test)) == 0:
        raise ValueError("De train-, validatie- of testset is leeg. Controleer het aantal datums.")

    print(
        f"Train: {len(x_train)} vensters | "
        f"Validatie: {len(x_validation)} | Test: {len(x_test)}"
    )
    print(
        f"Elke invoer bevat {SEQ_LENGTH} dagen x {combined_values.shape[1]} kenmerken "
        f"({len(provinces)} provincies + 2 weekdagkenmerken)."
    )

    train_loader = make_loader(x_train, y_train, shuffle=True)
    validation_loader = make_loader(x_validation, y_validation, shuffle=False)

    model = ProvinceLSTM(
        input_size=combined_values.shape[1],
        output_size=len(provinces),
    ).to(device)
    loss_function = nn.HuberLoss(delta=0.05)
    optimizer = torch.optim.Adam(
        model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY
    )

    best_validation_loss = float("inf")
    best_state = None
    epochs_without_improvement = 0

    print("\nStart training...")
    for epoch in range(1, EPOCHS + 1):
        model.train()
        train_losses = []
        for batch_x, batch_y in train_loader:
            batch_x = batch_x.to(device)
            batch_y = batch_y.to(device)

            optimizer.zero_grad()
            output = model(batch_x)
            loss = loss_function(output, batch_y)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            train_losses.append(loss.item())

        model.eval()
        validation_losses = []
        with torch.no_grad():
            for batch_x, batch_y in validation_loader:
                batch_x = batch_x.to(device)
                batch_y = batch_y.to(device)
                validation_losses.append(loss_function(model(batch_x), batch_y).item())

        mean_train_loss = float(np.mean(train_losses))
        mean_validation_loss = float(np.mean(validation_losses))

        if mean_validation_loss < best_validation_loss:
            best_validation_loss = mean_validation_loss
            best_state = copy.deepcopy(model.state_dict())
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1

        if epoch == 1 or epoch % 10 == 0:
            print(
                f"Epoch {epoch:03d}/{EPOCHS} | "
                f"train loss: {mean_train_loss:.5f} | "
                f"validatie loss: {mean_validation_loss:.5f}"
            )

        if epochs_without_improvement >= PATIENCE:
            print(f"Early stopping na epoch {epoch}.")
            break

    if best_state is None:
        raise RuntimeError("Het model heeft geen beste trainingsversie kunnen opslaan.")
    model.load_state_dict(best_state)

    # Een-stap-vooruit testen: voor iedere testdag gebruiken we de voorgaande
    # echte SEQ_LENGTH dagen. Zet voorspellingen terug naar aantallen.
    predicted_scaled = predict(model, x_test, device)
    actual_log = scaler.inverse_transform(y_test)
    predicted_log = scaler.inverse_transform(predicted_scaled)
    actual = np.maximum(np.expm1(actual_log), 0)
    predicted = np.maximum(np.expm1(predicted_log), 0)

    # Simpele baseline: morgen is gelijk aan de laatst waargenomen dag.
    # Pak alleen de eerste 12 kolommen (de provincies) en zet terug naar aantallen.
    baseline_scaled = x_test[:, -1, :len(provinces)]
    baseline_log = scaler.inverse_transform(baseline_scaled)
    baseline = np.maximum(np.expm1(baseline_log), 0)

    lstm_metrics = calculate_metrics(actual, predicted)
    baseline_metrics = calculate_metrics(actual, baseline)

    per_province = []
    for i, province in enumerate(provinces):
        scores = calculate_metrics(actual[:, i], predicted[:, i])
        per_province.append({"provincie": province, **scores})
    pd.DataFrame(per_province).to_csv(
        OUTPUT_DIR / "fouten_per_provincie.csv", index=False, encoding="utf-8-sig"
    )

    print("\nResultaten op de testperiode (in gemelde personen per dag):")
    print(f"LSTM       MAE: {lstm_metrics['MAE']:.2f} | RMSE: {lstm_metrics['RMSE']:.2f}")
    print(f"Basismodel MAE: {baseline_metrics['MAE']:.2f} | RMSE: {baseline_metrics['RMSE']:.2f}")
    print("Een lagere MAE/RMSE betekent een kleinere fout.")

    save_test_results(test_dates, provinces, actual, predicted, baseline)

    # Sla model en scaler op, zodat dezelfde omzetting later opnieuw gebruikt kan worden.
    torch.save(
        {
            "model_state_dict": model.state_dict(),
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
        OUTPUT_DIR / "lstm_model.pth",
    )
    joblib.dump(scaler, OUTPUT_DIR / "lstm_scaler.joblib")

    # Voorspel de volgende zeven dagen. Hiervoor gebruikt elke stap ook de vorige voorspelling.
    forecast_dates = pd.date_range(
        dates[-1] + pd.Timedelta(days=1), periods=FORECAST_DAYS, freq="D"
    )
    forecast_weekdays = make_weekday_features(forecast_dates)

    model.eval()
    current_window = combined_values[-SEQ_LENGTH:].copy()
    forecast_scaled = []
    with torch.no_grad():
        for step in range(FORECAST_DAYS):
            input_tensor = torch.tensor(
                current_window[np.newaxis, :, :], dtype=torch.float32, device=device
            )
            next_scaled = model(input_tensor).cpu().numpy()[0]
            # Geen negatieve voorspelde waarden toelaten.
            next_scaled = np.maximum(next_scaled, 0.0)
            forecast_scaled.append(next_scaled)

            next_step = np.concatenate([next_scaled, forecast_weekdays[step]])
            current_window = np.vstack([current_window[1:], next_step]).astype(np.float32)

    # Terug van geschaalde logwaarden naar aantallen meldingen.
    forecast_log = scaler.inverse_transform(np.asarray(forecast_scaled))
    forecast_values = np.maximum(np.expm1(forecast_log), 0)
    forecast_values = np.rint(forecast_values).astype(int)

    forecast_df = pd.DataFrame(forecast_values, columns=provinces)
    forecast_df.insert(0, "Date", forecast_dates.strftime("%Y-%m-%d"))
    forecast_df.to_csv(
        OUTPUT_DIR / "lstm_voorspelling_7_dagen.csv", index=False, encoding="utf-8-sig"
    )

    json_result = {
        "model": "LSTM (PyTorch)",
        "target": "dagelijkse RIVM-meldingen van positief geteste personen",
        "forecast_days": FORECAST_DAYS,
        "sequence_length": SEQ_LENGTH,
        "input_transform": "log1p",
        "last_historical_date": dates[-1].strftime("%Y-%m-%d"),
        "provinces": provinces,
        "forecast": [
            {
                "date": forecast_dates[i].strftime("%Y-%m-%d"),
                "values": {
                    province: int(forecast_values[i, j])
                    for j, province in enumerate(provinces)
                },
            }
            for i in range(FORECAST_DAYS)
        ],
        "test_metrics": {
            "lstm": lstm_metrics,
            "persistence_baseline": baseline_metrics,
        },
        "data_note": (
            "Historische RIVM-meldingen. Dit zijn gemelde positieve tests en niet alle "
            "daadwerkelijke besmettingen. De bronreeks wordt sinds 1 april 2023 niet bijgewerkt."
        ),
    }
    with (OUTPUT_DIR / "lstm_voorspelling_7_dagen.json").open("w", encoding="utf-8") as file:
        json.dump(json_result, file, ensure_ascii=False, indent=2)

    print("\nKlaar! Bestanden opgeslagen in de map output:")
    for filename in [
        "lstm_model.pth",
        "lstm_scaler.joblib",
        "fouten_per_provincie.csv",
        "testvoorspellingen.csv",
        "testresultaten_provincies.png",
        "testresultaten_nederland.png",
        "lstm_voorspelling_7_dagen.csv",
        "lstm_voorspelling_7_dagen.json",
    ]:
        print(f"  - output/{filename}")


if __name__ == "__main__":
    main()