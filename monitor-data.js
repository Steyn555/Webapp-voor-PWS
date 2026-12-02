/* ============================================================
 * VirusMonitor – demo-databron
 * ------------------------------------------------------------
 * Alle cijfers uit deze module zijn VERZONNEN demo-data voor het
 * profielwerkstuk. Er wordt geen enkele externe API gebruikt.
 *
 * De reeksen worden deterministisch berekend (vaste seed per
 * provincie), zodat de cijfers overal in de app consistent zijn:
 *   - de som van de laatste 7 dagen besmettingen is gelijk aan de
 *     waarde op de kaart (province.base.besmettingen)
 *   - het R-getal, de vaccinatiegraad en het rioolwater eindigen
 *     precies op de kaartwaarden
 * ============================================================ */

import { PROVINCES, getProvinceById } from './nl-map-data.js';

export const HISTORY_DAYS = 120;
export const NATIONAL_ID = 'nederland';

/* ---------- Deterministische toevalsgenerator (mulberry32) ---------- */

function hashString(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(v, min, max) {
  return Math.min(max, Math.max(min, v));
}

/* Zachte ruis: dagwaarden die een beetje om het patroon heen zwieren */
function smoothNoise(rand, n, amp) {
  const raw = [];
  for (let i = 0; i < n; i++) raw.push((rand() * 2 - 1) * amp);

  const out = [];
  for (let i = 0; i < n; i++) {
    const a = raw[Math.max(0, i - 1)];
    const b = raw[i];
    const c = raw[Math.min(n - 1, i + 1)];
    out.push((a + b + c) / 3);
  }
  return out;
}

/* Groeicurve: langzame start, stijging, en de piek ligt nog vooruit */
function ramp(t, k, t0) {
  return 0.5 * (1 + Math.tanh(k * (t - t0)));
}

/* ---------- Reeksen per provincie ---------- */

const seriesCache = new Map();

function buildProvinceSeries(p) {
  const rand = mulberry32(hashString('virusmonitor:' + p.id));
  const laatste = HISTORY_DAYS - 1;

  const C = p.base.besmettingen / 7;          // huidig dagniveau per 100.000
  const vloer = C * (0.14 + rand() * 0.08);   // basisniveau aan het begin
  const k = 0.032 + Math.max(0, p.base.rgetal - 0.85) * 0.07;
  const t0 = laatste - 0.523 / k;             // zorgt dat ramp(laatste) ≈ 0,74
  const ruis = smoothNoise(rand, HISTORY_DAYS, 0.035);
  const eindRamp = ramp(laatste, k, t0);

  /* Nieuwe besmettingen per dag (per 100.000) */
  const cases = [];
  for (let t = 0; t < HISTORY_DAYS; t++) {
    const niveau = vloer + (C - vloer) * (ramp(t, k, t0) / eindRamp);
    cases.push(Math.max(0.4, niveau * (1 + ruis[t])));
  }

  /* Schalen zodat de laatste week exact gelijk is aan de kaartwaarde */
  let som = 0;
  for (let t = laatste - 6; t <= laatste; t++) som += cases[t];
  const factor = p.base.besmettingen / som;
  for (let t = 0; t < HISTORY_DAYS; t++) cases[t] *= factor;

  /* R-getal: volgt de groei van de besmettingen,
     en eindigt precies op de waarde van de kaart */
  const r = [];
  for (let t = 0; t < HISTORY_DAYS; t++) {
    const toekomst = cases[Math.min(t + 4, laatste)];
    const rRuW = clamp(toekomst / Math.max(cases[t], 0.2), 0.8, 2.5);
    const trek = Math.pow(t / laatste, 3);
    r.push(
      clamp(
        rRuW * (1 - trek) + p.base.rgetal * trek + ruis[t] * 0.35 * (1 - trek),
        0.8,
        2.6
      )
    );
  }
  r[laatste] = p.base.rgetal;

  /* Vaccinatiegraad: loopt langzaam op naar de kaartwaarde */
  const vaccDelta = 2.5 + rand() * 2;
  const vaccRuis = smoothNoise(rand, HISTORY_DAYS, 0.14);
  const vacc = [];
  for (let t = 0; t < HISTORY_DAYS; t++) {
    const x = t / laatste;
    vacc.push(
      clamp(p.base.vaccin - vaccDelta * (1 - x) + vaccRuis[t] * Math.sin(Math.PI * x), 40, 96)
    );
  }
  vacc[laatste] = p.base.vaccin;

  /* Rioolwater: volgt de besmettingen, eindigt op de kaartwaarde */
  const waterRuis = smoothNoise(rand, HISTORY_DAYS, 0.05);
  const sewage = cases.map(
    (c, t) => p.base.rioolwater * (c / C) * (1 + waterRuis[t])
  );
  sewage[laatste] = p.base.rioolwater;

  /* Afgeleide reeksen (per 100.000) */
  const hosp = cases.map((c) => c * 0.017);
  const recovered = [];
  const deceased = [];
  let cum = 0;
  for (let t = 0; t < HISTORY_DAYS; t++) {
    cum += cases[t];
    recovered.push(cum * 0.985);
    deceased.push(cum * 0.004);
  }

  return { cases, r, vacc, sewage, hosp, recovered, deceased };
}

function buildNationalSeries() {
  const totPop = PROVINCES.reduce((a, p) => a + p.population, 0);
  const dagen = HISTORY_DAYS;
  const som = {
    cases: new Array(dagen).fill(0),
    r: new Array(dagen).fill(0),
    vacc: new Array(dagen).fill(0),
    sewage: new Array(dagen).fill(0),
    hosp: new Array(dagen).fill(0),
  };

  for (const p of PROVINCES) {
    const s = getSeries(p.id);
    for (let t = 0; t < dagen; t++) {
      som.cases[t] += s.cases[t] * p.population;
      som.r[t] += s.r[t] * p.population;
      som.vacc[t] += s.vacc[t] * p.population;
      som.sewage[t] += s.sewage[t] * p.population;
      som.hosp[t] += s.hosp[t] * p.population;
    }
  }

  const laatste = dagen - 1;
  const national = {
    cases: som.cases.map((v) => v / totPop),
    r: som.r.map((v) => v / totPop),
    vacc: som.vacc.map((v) => v / totPop),
    sewage: som.sewage.map((v) => v / totPop),
    hosp: som.hosp.map((v) => v / totPop),
  };

  /* Herstelden en overleden: cumulatief optellen per dag */
  const recovered = [];
  const deceased = [];
  let cum = 0;
  for (let t = 0; t < dagen; t++) {
    cum += national.cases[t];
    recovered.push(cum * 0.985);
    deceased.push(cum * 0.004);
  }
  national.recovered = recovered;
  national.deceased = deceased;

  /* Laatste week exact gelijk laten zijn aan het nationale kaartgetal */
  let week = 0;
  for (let t = laatste - 6; t <= laatste; t++) week += national.cases[t];

  return national;
}

/* Publieke functie: reeks voor 'nederland' of een provincie-id */
export function getSeries(regionId) {
  const id = !regionId || regionId === NATIONAL_ID ? NATIONAL_ID : regionId;

  if (seriesCache.has(id)) return seriesCache.get(id);

  let reeks;
  if (id === NATIONAL_ID) {
    reeks = buildNationalSeries();
  } else {
    const p = getProvinceById(id);
    if (!p) return null;
    reeks = buildProvinceSeries(p);
  }

  seriesCache.set(id, reeks);
  return reeks;
}

/* ---------- Datums ---------- */

const MAANDEN = ['jan', 'feb', 'mrt', 'apr', 'mei', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec'];

export function dayDate(t) {
  const nu = new Date();
  return new Date(nu.getTime() - (HISTORY_DAYS - 1 - t) * 86400000);
}

export function fmtDate(d) {
  return d.getDate() + ' ' + MAANDEN[d.getMonth()];
}

/* ---------- Getallen (Nederlands formaat) ---------- */

export function fmtInt(v) {
  return Math.round(v).toLocaleString('nl-NL');
}

export function fmt1(v) {
  return v.toLocaleString('nl-NL', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

export function fmtR(v) {
  return v.toLocaleString('nl-NL', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtSigned(v, decimalen = 0) {
  const afgerond = decimalen ? v.toFixed(decimalen) : String(Math.round(v));
  const nl = decimalen ? afgerond.replace('.', ',') : Number(afgerond).toLocaleString('nl-NL');
  return (v >= 0 ? '+' : '\u2212') + nl.replace('-', '');
}

/* ---------- Actuele cijfers ---------- */

export function getCurrentStats(regionId) {
  const s = getSeries(regionId);
  if (!s) return null;

  const laatste = HISTORY_DAYS - 1;

  const weekSom = (arr) => {
    let a = 0;
    for (let t = laatste - 6; t <= laatste; t++) a += arr[t];
    return a;
  };
  const vorigeWeekSom = (arr) => {
    let a = 0;
    for (let t = laatste - 13; t <= laatste - 7; t++) a += arr[t];
    return a;
  };

  const cases7 = weekSom(s.cases);
  const cases7Vorig = vorigeWeekSom(s.cases);
  const vacc = s.vacc[laatste];
  const vaccVorig = s.vacc[laatste - 7];
  const sewage = s.sewage[laatste];
  const sewageVorig = s.sewage[laatste - 7];
  const hosp = s.hosp[laatste];
  const hospVorig = s.hosp[laatste - 7];

  let populatie;
  if (!regionId || regionId === NATIONAL_ID) {
    populatie = PROVINCES.reduce((a, p) => a + p.population, 0);
  } else {
    const p = getProvinceById(regionId);
    populatie = p ? p.population : 0;
  }

  return {
    id: !regionId || regionId === NATIONAL_ID ? NATIONAL_ID : regionId,
    populatie,
    cases7,
    cases7Vorig,
    casesDeltaPct: (cases7 / cases7Vorig - 1) * 100,
    r: s.r[laatste],
    rVorig: s.r[laatste - 7],
    vacc,
    vaccVorig,
    sewage,
    sewageVorig,
    sewageDeltaPct: (sewage / sewageVorig - 1) * 100,
    hosp,
    hospVorig,
    hospDeltaPct: (hosp / hospVorig - 1) * 100,
    hersteld: s.recovered[laatste],
    hersteldDezeWeek: s.recovered[laatste] - s.recovered[laatste - 7],
    overleden: s.deceased[laatste],
  };
}

/* ---------- Stijgers van deze week ---------- */

export function getTopRisers(n = 3) {
  return PROVINCES
    .map((p) => {
      const st = getCurrentStats(p.id);
      return { id: p.id, naam: p.name, deltaPct: st.casesDeltaPct, cases7: st.cases7 };
    })
    .sort((a, b) => b.deltaPct - a.deltaPct)
    .slice(0, n);
}

/* ---------- Wekelijkse cijfers ---------- */

export function getWeekly(regionId, weken = 12) {
  const s = getSeries(regionId);
  if (!s) return [];

  const laatste = HISTORY_DAYS - 1;
  const out = [];

  for (let w = weken - 1; w >= 0; w--) {
    let som = 0;
    const einde = laatste - w * 7;
    for (let t = einde - 6; t <= einde; t++) som += s.cases[t];
    out.push({ label: fmtDate(dayDate(einde - 6)), waarde: som });
  }
  return out;
}

/* ---------- Provincietabel ---------- */

export function getProvinceRows() {
  const rows = PROVINCES.map((p) => {
    const st = getCurrentStats(p.id);
    return {
      id: p.id,
      naam: p.name,
      inwoners: p.population,
      cases7: st.cases7,
      deltaPct: st.casesDeltaPct,
      r: st.r,
      vaccin: st.vacc,
      rioolwater: st.sewage,
    };
  });

  const nl = getCurrentStats(NATIONAL_ID);
  const land = {
    id: NATIONAL_ID,
    naam: 'Nederland',
    inwoners: nl.populatie,
    cases7: nl.cases7,
    deltaPct: nl.casesDeltaPct,
    r: nl.r,
    vaccin: nl.vacc,
    rioolwater: nl.sewage,
  };

  return { land, rijen: rows };
}

/* ---------- Leeftijdsverdeling (demo) ---------- */

export const AGE_GROUPS = ['0\u201312', '13\u201324', '25\u201359', '60+'];

export function getAgeDistribution(regionId) {
  const id = !regionId || regionId === NATIONAL_ID ? NATIONAL_ID : regionId;
  const rand = mulberry32(hashString('leeftijd:' + id));
  const basis = [11, 21, 42, 26];
  const waarden = basis.map((b) => b * (0.85 + rand() * 0.3));

  const totaal = waarden.reduce((a, b) => a + b, 0);
  const afgerond = waarden.map((w) => Math.round((w / totaal) * 100));
  const verschil = 100 - afgerond.reduce((a, b) => a + b, 0);
  afgerond[afgerond.length - 1] += verschil;
  return afgerond;
}

/* ---------- Voorspelling (demo-model) ---------- */

export const SCENARIOS = [
  {
    id: 'trend',
    label: 'Huidige trend',
    uitleg: 'Het R-getal blijft zoals het nu is.',
  },
  {
    id: 'maatregelen',
    label: 'Maatregelen',
    uitleg: 'Het R-getal daalt met 0,3 door maatregelen.',
  },
  {
    id: 'variant',
    label: 'Nieuwe variant',
    uitleg: 'Het R-getal stijgt met 0,4 door een nieuwe variant.',
  },
];

export const HORIZONS = [
  { days: 7, label: '1 week' },
  { days: 14, label: '2 weken' },
  { days: 28, label: '4 weken' },
];

export function getForecast(regionId, scenarioId, horizonDays) {
  const s = getSeries(regionId);
  if (!s) return null;

  const laatste = HISTORY_DAYS - 1;
  const C = s.cases[laatste];
  const R = s.r[laatste];

  const rEff =
    scenarioId === 'maatregelen'
      ? Math.max(0.85, R - 0.3)
      : scenarioId === 'variant'
      ? Math.min(2.5, R + 0.4)
      : R;

  const g = Math.pow(rEff, 1 / 4); // groeifactor per dag (generatietijd 4 dagen)

  const punten = [];
  for (let i = 1; i <= horizonDays; i++) {
    const waarde = C * Math.pow(g, i);
    const onzekerheid = 0.08 + 0.012 * i; // marge wordt breder verder vooruit
    punten.push({
      i,
      waarde,
      laag: waarde * (1 - onzekerheid),
      hoog: waarde * (1 + onzekerheid),
    });
  }

  const laatsteWeek = punten.slice(-7);
  const weekEinde = laatsteWeek.reduce((a, p) => a + p.waarde, 0);
  const weekLaag = laatsteWeek.reduce((a, p) => a + p.laag, 0);
  const weekHoog = laatsteWeek.reduce((a, p) => a + p.hoog, 0);

  let cases7 = 0;
  for (let t = laatste - 6; t <= laatste; t++) cases7 += s.cases[t];

  return {
    scenarioId,
    horizonDays,
    rEff,
    rHuidig: R,
    groeiPerWeek: Math.pow(g, 7),
    punten,
    weekEinde,
    weekLaag,
    weekHoog,
    huidigeWeek: cases7,
  };
}

/* ---------- Historische RIVM-voorspellingen (predictions.json) ---------- */

export const PREDICTION_HORIZONS = [
  { days: 7, label: '1 week' },
  { days: 14, label: '2 weken' },
  { days: 21, label: '3 weken' },
  { days: 28, label: '4 weken' },
];

export const PROVINCE_ID_TO_PREDICTION_NAME = {
  drenthe: 'Drenthe',
  flevoland: 'Flevoland',
  friesland: 'Fryslân',
  gelderland: 'Gelderland',
  groningen: 'Groningen',
  limburg: 'Limburg',
  'noord-brabant': 'Noord-Brabant',
  'noord-holland': 'Noord-Holland',
  overijssel: 'Overijssel',
  utrecht: 'Utrecht',
  zeeland: 'Zeeland',
  'zuid-holland': 'Zuid-Holland',
};

const PREDICTION_NAME_TO_PROVINCE_ID = Object.fromEntries(
  Object.entries(PROVINCE_ID_TO_PREDICTION_NAME).flatMap(([id, name]) => [
    [name.toLowerCase(), id],
    [id.toLowerCase(), id],
  ])
);
PREDICTION_NAME_TO_PROVINCE_ID['friesland'] = 'friesland';
PREDICTION_NAME_TO_PROVINCE_ID['fryslan'] = 'friesland';

export function mapPredictionProvinceNameToId(name) {
  if (!name || typeof name !== 'string') return null;
  return PREDICTION_NAME_TO_PROVINCE_ID[name.trim().toLowerCase()] || null;
}

export function getPredictionProvinceName(regionId) {
  if (!regionId || regionId === NATIONAL_ID) return null;
  return PROVINCE_ID_TO_PREDICTION_NAME[regionId] || null;
}

export function fmtIsoDate(isoDate, withYear = false) {
  if (!isoDate || typeof isoDate !== 'string') return '';
  const parts = isoDate.split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return isoDate;
  const [year, month, day] = parts;
  const mLabel = MAANDEN[month - 1] || '';
  return withYear ? `${day} ${mLabel} ${year}` : `${day} ${mLabel}`;
}

let predictionsCache = null;
let predictionsPromise = null;

export async function loadPredictions(url = 'data/predictions.json') {
  if (predictionsCache) return predictionsCache;
  if (!predictionsPromise) {
    predictionsPromise = fetch(url, { cache: 'no-cache' })
      .then((res) => {
        if (!res.ok) {
          throw new Error(`HTTP ${res.status} bij laden van voorspellingsdata`);
        }
        return res.json();
      })
      .then((data) => {
        if (!data || !data.models || !Array.isArray(data.forecast_horizons)) {
          throw new Error('Ongeldige structuur in predictions.json');
        }
        predictionsCache = data;
        return data;
      })
      .catch((err) => {
        predictionsPromise = null;
        throw err;
      });
  }
  return predictionsPromise;
}

export function buildHistoricalPredictionView(
  predictionsData,
  regionId,
  horizonDays,
  selectedDayIndex = null
) {
  if (!predictionsData || !predictionsData.models) return null;

  const availableHorizons = Array.isArray(predictionsData.forecast_horizons)
    ? predictionsData.forecast_horizons
    : [7, 14, 21, 28];
  const resolvedHorizon = availableHorizons.includes(Number(horizonDays))
    ? Number(horizonDays)
    : availableHorizons[0];
  const modelEntry = predictionsData.models[String(resolvedHorizon)];
  if (!modelEntry || !Array.isArray(modelEntry.forecast) || modelEntry.forecast.length === 0) {
    return null;
  }

  const resolvedRegionId = !regionId || regionId === NATIONAL_ID ? NATIONAL_ID : regionId;
  const isNational = resolvedRegionId === NATIONAL_ID;
  const provinceMeta = isNational ? null : getProvinceById(resolvedRegionId);
  const provJsonName = isNational ? null : getPredictionProvinceName(resolvedRegionId);
  if (!isNational && (!provinceMeta || !provJsonName)) return null;

  const errMargin = modelEntry.empirical_error_margin || {};
  const maeSteps = isNational
    ? errMargin.national_mae_per_step || []
    : errMargin.province_mae_per_step || [];

  const points = modelEntry.forecast.map((entry, idx) => {
    const rawVal = isNational
      ? Number(entry.national_total ?? 0)
      : Number((entry.values && entry.values[provJsonName]) ?? 0);
    const value = Math.max(0, rawVal);
    const maeMargin = Math.max(0, Number(maeSteps[idx] ?? 0));

    const provinceValuesById = {};
    if (entry.values) {
      for (const [jsonProv, val] of Object.entries(entry.values)) {
        const pid = mapPredictionProvinceNameToId(jsonProv);
        if (pid) provinceValuesById[pid] = Math.max(0, Number(val ?? 0));
      }
    }

    return {
      index: idx,
      date: entry.date,
      shortDate: fmtIsoDate(entry.date, false),
      fullDate: fmtIsoDate(entry.date, true),
      value,
      maeMargin,
      low: Math.max(0, value - maeMargin),
      high: value + maeMargin,
      nationalTotal: Math.max(0, Number(entry.national_total ?? 0)),
      provinceValuesById,
    };
  });

  const maxIdx = points.length - 1;
  const clampedDayIndex =
    selectedDayIndex == null
      ? maxIdx
      : Math.max(0, Math.min(maxIdx, Number(selectedDayIndex)));

  const testMetrics = modelEntry.test_metrics || {};
  const valMetrics = modelEntry.validation_metrics || {};
  const provTest = provJsonName && testMetrics.per_province ? testMetrics.per_province[provJsonName] : null;

  const periodTotal = points.reduce((sum, p) => sum + p.value, 0);

  return {
    regionId: resolvedRegionId,
    regionName: isNational ? 'Nederland' : provinceMeta.name,
    isNational,
    horizonDays: resolvedHorizon,
    historicalFrom: predictionsData.historical_data_from || '2020-02-28',
    historicalUntil: predictionsData.historical_data_until || '2023-03-31',
    historicalDays: Number(predictionsData.historical_days || 1128),
    disclaimer: predictionsData.disclaimer || '',
    limitations: Array.isArray(predictionsData.limitations) ? predictionsData.limitations : [],
    model: modelEntry.model || 'Onbekend model',
    modelParams: modelEntry.model_params || {},
    selectionBasis: modelEntry.selection_basis || '',
    noteOnDifferences: modelEntry.note_on_differences || '',
    empiricalNote: errMargin.note || '',
    points,
    selectedDayIndex: clampedDayIndex,
    selectedPoint: points[clampedDayIndex],
    firstPoint: points[0],
    lastPoint: points[maxIdx],
    periodTotal,
    periodAverage: periodTotal / points.length,
    metrics: {
      regionalMAE: isNational
        ? Number(testMetrics.national_MAE ?? 0)
        : Number(provTest?.MAE ?? testMetrics.MAE ?? 0),
      regionalRMSE: isNational
        ? Number(testMetrics.national_RMSE ?? 0)
        : Number(provTest?.RMSE ?? testMetrics.RMSE ?? 0),
      provinceAvgMAE: Number(testMetrics.MAE ?? 0),
      provinceAvgRMSE: Number(testMetrics.RMSE ?? 0),
      nationalMAE: Number(testMetrics.national_MAE ?? 0),
      nationalRMSE: Number(testMetrics.national_RMSE ?? 0),
      validationMAE: Number(valMetrics.MAE ?? 0),
      validationRMSE: Number(valMetrics.RMSE ?? 0),
      validationNationalMAE: Number(valMetrics.national_MAE ?? 0),
      validationNationalRMSE: Number(valMetrics.national_RMSE ?? 0),
      p90AbsErrorProvince: Number(errMargin.province_p90_abs_error ?? 0),
    },
  };
}

