"""Genereer de definitieve VirusMonitor-voorspellingen (7, 14, 21 en 28 dagen) als JSON.

Gebruikt voor iedere voorspellingstermijn het beste model uit output/modelselectie.json
(gegenereerd door compare_models.py).

Uitvoeren vanuit de RNN-map:
    .\\.venv\\Scripts\\python.exe .\\predict.py
Optioneel direct kopiëren naar de webapp:
    .\\.venv\\Scripts\\python.exe .\\predict.py --copy-to ..\\Webapp-voor-PWS\\data\\predictions.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch

from compare_models import (
    damped_trend_forecast,
    moving_average_7_forecast,
    persistence_forecast,
    seasonal_naive_forecast,
)
from train_lstm import (
    DROPOUT,
    HIDDEN_SIZE,
    NUM_LAYERS,
    OUTPUT_DIR,
    ProvinceLSTM,
    SEQ_LENGTH,
    load_data,
    make_weekday_features,
)

HORIZONS = [7, 14, 21, 28]


def load_lstm_artifacts(device: torch.device) -> tuple[ProvinceLSTM, object, int]:
    compare_ckpt = OUTPUT_DIR / "compare_lstm_model.pth"
    compare_scaler = OUTPUT_DIR / "compare_lstm_scaler.joblib"
    fallback_ckpt = OUTPUT_DIR / "lstm_model.pth"
    fallback_scaler = OUTPUT_DIR / "lstm_scaler.joblib"

    if compare_ckpt.exists() and compare_scaler.exists():
        ckpt_path, scaler_path = compare_ckpt, compare_scaler
    elif fallback_ckpt.exists() and fallback_scaler.exists():
        ckpt_path, scaler_path = fallback_ckpt, fallback_scaler
    else:
        raise FileNotFoundError(
            "Geen getraind LSTM-checkpoint gevonden. Voer eerst compare_models.py uit."
        )

    checkpoint = torch.load(ckpt_path, map_location=device, weights_only=False)
    scaler = joblib.load(scaler_path)

    provinces = checkpoint["provinces"]
    seq_length = int(checkpoint.get("sequence_length", SEQ_LENGTH))
    input_size = int(checkpoint.get("input_size", len(provinces) + 2))
    output_size = int(checkpoint.get("output_size", len(provinces)))
    hidden_size = int(checkpoint.get("hidden_size", HIDDEN_SIZE))
    num_layers = int(checkpoint.get("num_layers", NUM_LAYERS))
    dropout = float(checkpoint.get("dropout", DROPOUT))

    model = ProvinceLSTM(
        input_size=input_size,
        output_size=output_size,
        hidden_size=hidden_size,
        num_layers=num_layers,
        dropout=dropout,
    ).to(device)
    model.load_state_dict(checkpoint["model_state_dict"])
    model.eval()
    return model, scaler, seq_length


def forecast_with_lstm(
    model: ProvinceLSTM,
    scaler: object,
    seq_length: int,
    raw_values: np.ndarray,
    dates: pd.DatetimeIndex,
    forecast_dates: pd.DatetimeIndex,
    device: torch.device,
) -> np.ndarray:
    scaled_values = scaler.transform(np.log1p(raw_values)).astype(np.float32)
    hist_weekdays = make_weekday_features(dates)
    combined_history = np.hstack([scaled_values, hist_weekdays]).astype(np.float32)
    future_weekdays = make_weekday_features(forecast_dates)

    horizon = len(forecast_dates)
    num_provinces = raw_values.shape[1]
    current_window = combined_history[-seq_length:].copy()
    forecast_scaled = np.zeros((horizon, num_provinces), dtype=np.float32)

    with torch.no_grad():
        for step in range(horizon):
            input_tensor = torch.tensor(
                current_window[np.newaxis, :, :], dtype=torch.float32, device=device
            )
            next_scaled = model(input_tensor).cpu().numpy()[0]
            next_scaled = np.maximum(next_scaled, 0.0)
            forecast_scaled[step] = next_scaled

            next_step = np.concatenate([next_scaled, future_weekdays[step]])
            current_window = np.vstack([current_window[1:], next_step]).astype(np.float32)

    forecast_log = scaler.inverse_transform(forecast_scaled)
    return np.maximum(np.expm1(forecast_log), 0.0)


def generate_horizon_forecast(
    model_name: str,
    raw_values: np.ndarray,
    dates: pd.DatetimeIndex,
    horizon: int,
    damped_params: dict | None,
    lstm_bundle: tuple[ProvinceLSTM, object, int] | None,
    device: torch.device,
) -> tuple[pd.DatetimeIndex, np.ndarray]:
    forecast_dates = pd.date_range(
        dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D"
    )

    if model_name == "Persistence":
        raw_pred = persistence_forecast(raw_values, horizon)
    elif model_name == "Zevendaags gemiddelde":
        raw_pred = moving_average_7_forecast(raw_values, horizon)
    elif model_name == "Seasonal naive":
        raw_pred = seasonal_naive_forecast(raw_values, horizon)
    elif model_name == "Damped trend":
        params = damped_params or {"ma_window": 7, "damping": 0.85}
        raw_pred = damped_trend_forecast(
            raw_values,
            horizon,
            ma_window=int(params["ma_window"]),
            damping=float(params["damping"]),
        )
    elif model_name == "LSTM":
        if lstm_bundle is None:
            raise RuntimeError("LSTM geselecteerd, maar geen model geladen.")
        model, scaler, seq_length = lstm_bundle
        raw_pred = forecast_with_lstm(
            model, scaler, seq_length, raw_values, dates, forecast_dates, device
        )
    else:
        raise ValueError(f"Onbekend model in modelselectie.json: {model_name}")

    # Garantie: nooit negatieve voorspellingen; afronden op gehele gemelde personen.
    clean_pred = np.rint(np.maximum(raw_pred, 0.0)).astype(int)
    return forecast_dates, clean_pred


def build_predictions_payload(copy_to: Path | None = None) -> dict:
    selection_file = OUTPUT_DIR / "modelselectie.json"
    if not selection_file.exists():
        raise FileNotFoundError(
            f"Bestand niet gevonden: {selection_file}\n"
            "Voer eerst compare_models.py uit zodat de modelselectie bekend is."
        )

    with selection_file.open("r", encoding="utf-8") as f:
        selection_data = json.load(f)

    df, provinces = load_data()
    dates = df.index
    raw_values = df.to_numpy(dtype=np.float32)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    needs_lstm = any(
        selection_data["horizons"][str(h)]["model"] == "LSTM" for h in HORIZONS
    )
    lstm_bundle = load_lstm_artifacts(device) if needs_lstm else None

    models_output: dict[str, dict] = {}
    for horizon in HORIZONS:
        h_key = str(horizon)
        h_info = selection_data["horizons"][h_key]
        selected_model = h_info["model"]
        damped_params = h_info.get("damped_trend_params")

        forecast_dates, pred_matrix = generate_horizon_forecast(
            model_name=selected_model,
            raw_values=raw_values,
            dates=dates,
            horizon=horizon,
            damped_params=damped_params,
            lstm_bundle=lstm_bundle,
            device=device,
        )

        # Dubbele veiligheidscheck: geen negatieve waarden in de uiteindelijke uitvoer.
        if np.any(pred_matrix < 0):
            raise ValueError(f"Negatieve voorspelling aangetroffen voor horizon {horizon}.")

        forecast_list = []
        for step_idx, day in enumerate(forecast_dates):
            province_values = {
                province: int(pred_matrix[step_idx, prov_idx])
                for prov_idx, province in enumerate(provinces)
            }
            forecast_list.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "values": province_values,
                    "national_total": int(sum(province_values.values())),
                }
            )

        models_output[h_key] = {
            "model": selected_model,
            "selection_basis": "Laagste gemiddelde provinciale MAE op de validatieperiode",
            "model_params": damped_params,
            "validation_metrics": h_info["validation_metrics"],
            "test_metrics": h_info["test_metrics"],
            "empirical_error_margin": {
                "note": (
                    "Empirische gemiddelde fout (MAE) uit historische validatiebacktests; "
                    "dit is geen statistisch betrouwbaarheidsinterval."
                ),
                "province_mae_per_step": h_info["validation_metrics"][
                    "empirical_mae_per_step_province_avg"
                ],
                "national_mae_per_step": h_info["validation_metrics"][
                    "empirical_mae_per_step_national"
                ],
                "province_p90_abs_error": h_info["validation_metrics"][
                    "empirical_p90_abs_error_province"
                ],
            },
            "note_on_differences": h_info.get("note_on_differences", ""),
            "forecast": forecast_list,
        }

    payload = {
        "model_version": "1.0",
        "historical_data_from": dates[0].strftime("%Y-%m-%d"),
        "historical_data_until": dates[-1].strftime("%Y-%m-%d"),
        "historical_days": int(len(dates)),
        "historical_demo": True,
        "provinces": provinces,
        "forecast_horizons": HORIZONS,
        "disclaimer": (
            "Deze voorspellingen zijn gebaseerd op historische COVID-19-meldingen van het RIVM "
            "tot en met 31 maart 2023. De gegevens zijn niet actueel en de voorspellingen vormen "
            "geen actuele verwachting van de virusverspreiding in Nederland."
        ),
        "models": models_output,
        "limitations": [
            "De gegevens zijn afkomstig van historische RIVM-meldingen (gemelde positieve tests, niet alle daadwerkelijke besmettingen).",
            "De gegevens worden sinds 1 april 2023 niet meer bijgewerkt.",
            "De voorspellingen zijn een historische modeldemonstratie en geen actuele besmettingscijfers.",
            "De onzekerheid neemt toe naarmate verder vooruit wordt voorspeld.",
            "Sinds voorjaar 2022 verviel het GGD-bevestigingstestbeleid na een zelftest, waardoor meldingen sterk daalden.",
        ],
    }

    output_path = OUTPUT_DIR / "predictions.json"
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Voorspellingen opgeslagen in: {output_path}")

    if copy_to is not None:
        copy_to.parent.mkdir(parents=True, exist_ok=True)
        with copy_to.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"Kopie opgeslagen voor webapp in: {copy_to}")

    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Exporteer definitieve VirusMonitor-voorspellingen.")
    parser.add_argument(
        "--copy-to",
        type=Path,
        default=None,
        help="Optioneel doelpad binnen de webapp, bijvoorbeeld ..\\Webapp-voor-PWS\\data\\predictions.json",
    )
    args = parser.parse_args()
    build_predictions_payload(copy_to=args.copy_to)


if __name__ == "__main__":
    main()