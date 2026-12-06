# VirusMonitor

### Historische cijfers, voorspellingen en simulatie van virusverspreiding in Nederland.

![Status](https://img.shields.io/badge/Status-PWS%20Project-blue?style=for-the-badge)
![Model](https://img.shields.io/badge/Model-Damped%20Trend%20%2B%20LSTM-purple?style=for-the-badge)
![Data](https://img.shields.io/badge/Data-RIVM%20COVID--19-teal?style=for-the-badge)
![Platform](https://img.shields.io/badge/Platform-Web%20Application-blue?style=for-the-badge)

**VirusMonitor** is een educatieve webapplicatie die de verspreiding van virussen in Nederland
interactief inzichtelijk maakt. De applicatie combineert een interactieve kaart van Nederland,
een epidemiologisch dashboard, een SIR-virussimulatie en modelvoorspellingen die vooraf met
Python zijn berekend op basis van historische RIVM-gegevens.

Het project is ontwikkeld als onderdeel van een profielwerkstuk (6 vwo) over de vraag hoe
Big Data en wiskundige modellen kunnen helpen bij het onderzoeken en bestrijden van pandemieën.

---

## Live website

**Website:** [VirusMonitor op GitHub Pages](https://steyn555.github.io/Webapp-voor-PWS/)

**Broncode:** [GitHub-repository](https://github.com/Steyn555/Webapp-voor-PWS)

---

## Onderdelen van de applicatie

| Onderdeel | Beschrijving |
|---|---|
| Interactieve kaart | De twaalf provincies van Nederland, ingekleurd naar besmettingen, R-getal, vaccinatiegraad of rioolwatermetingen. Provincies zijn selecteerbaar; de kaart ondersteunt vergrootglas-weergave, in- en uitzoomen (scrollwiel, pinch en knoppen) en verslepen. |
| Kaartmodus: historisch / voorspelling | Wissel tussen historische gegevens en voorspellingen die door het Python-model zijn berekend (perioden van 7, 14, 21 en 28 dagen). |
| Dashboard | Actuele epidemiologische kerncijfers per regio: besmettingen, R-getal, herstelden, ziekenhuisopnames, vaccinatiegraad en rioolwater, met trends en grafieken. |
| Statistieken | Vergelijking van provincies met staafdiagrammen, een sorteerbare gegevenstabel, verloop per week en leeftijdsverdeling. |
| Voorspelling | Vooruitblik per regio en scenario (huidige trend, maatregelen, nieuwe variant) met onzekerheidsmarge. |
| Virussimulatie | Interactieve SIR-simulatie waarin het aantal personen, besmettingskans, ziekteduur, thuisblijvers, vaccinatiegraad en overlijdenskans instelbaar zijn. |
| Informatiepagina's | Achtergrond over virussen, bekende pandemieën, vaccinatie en groepsimmuniteit, en Big Data. |

De applicatie is ontworpen met een mobiele uitstraling (telefoonlayout met bottom sheet en
tabbalk) en werkt ook op een computer. Bij het openen verschijnt een welkomstscherm; de
applicatie opent na het klikken op **Begin**.

---

## Gegevens: wat is echt en wat is demo?

De applicatie bevat twee soorten gegevens. Dit onderscheid is belangrijk:

**1. Historische gegevens en voorspellingen (echte RIVM-data)**
De voorspellingen op de kaart zijn gebaseerd op de openbare COVID-19-dataset van het RIVM en
het Python-voorspellingsmodel dat in dit project is ontwikkeld. De onderliggende historische
reeks loopt van 28 februari 2020 tot en met 31 maart 2023 (1128 dagen, twaalf provincies).

**2. Dashboardgegevens (voorbeelddata)**
Onderdelen van het dashboard en de statistiekpagina gebruiken gegenereerde voorbeeldgegevens,
gemodelleerd naar de structuur van echte RIVM/CBS-cijfers. Deze zijn bedoeld om de werking van
het dashboard te demonstreren en zijn in de applicatie duidelijk als *demo-data* gemarkeerd.

De virussimulatie is een vereenvoudigd SIR-model en levert geen voorspellingen, maar toont
principes van virusverspreiding.

---

## Technologieën

### Webapplicatie

| Technologie | Doel |
|---|---|
| HTML | Structuur van de applicatie |
| CSS | Vormgeving, thema's en animaties |
| JavaScript (ES modules) | Interactie, kaart, simulatie, grafieken en navigatie |
| SVG | Tekenen en selecteren van provincies op de kaart |
| Canvas | Radar-overlay en simulatiegrafieken |
| GeoJSON | Geografische grenzen van de twaalf provincies |
| Node.js + Express | Lokale ontwikkelserver |
| GitHub Pages | Publicatie van de statische website |

### Python-voorspellingsmodel

| Bibliotheek | Doel |
|---|---|
| Pandas | Inlezen, verwerken en samenvoegen van gegevens |
| NumPy | Wiskundige berekeningen |
| PyTorch | Bouwen en trainen van het LSTM-model |
| Scikit-learn | Schalen van gegevens en hulpmethoden |
| Matplotlib | Grafieken van modelresultaten |
| Joblib | Opslaan en inladen van modellen en instellingen |

De broncode is ontwikkeld in Visual Studio Code en wordt beheerd met Git en GitHub.

---

## Gegevensbronnen

### RIVM

De historische gegevens komen uit de openbare COVID-19-dataset van het
Rijksinstituut voor Volksgezondheid en Milieu:

- Website: https://www.rivm.nl/
- Open data: https://data.rivm.nl/covid-19/

Gebruikte bestanden (in `data/raw/`):

- `COVID-19_aantallen_gemeente_per_dag.csv`
- `COVID-19_aantallen_gemeente_per_dag_tm_03102021.csv`

Deze bestanden bevatten dagelijkse aantallen gemelde positieve tests per gemeente, met de
publicatiedatum, provincie en het aantal meldingen. Het model voorspelt gemelde positieve
tests, niet het werkelijke aantal besmettingen: niet iedereen is getest en het testbeleid is
tijdens de pandemie veranderd. De RIVM-reeks wordt sinds 1 april 2023 niet meer bijgewerkt;
de voorspellingen zijn daarom historische modelvoorspellingen.

### CBS en OpenStreetMap

Voor demografische context (bevolkingsaantallen) en de geografische ondergrond worden de
open data van het [CBS](https://www.cbs.nl/) en [OpenStreetMap](https://www.openstreetmap.org/)
als referentie gebruikt. De provinciegrenzen op de kaart komen uit de open
[CBS Gebiedsindelingen via PDOK](https://www.pdok.nl/introductie/-/article/cbs-gebiedsindelingen)
(CCBY 4.0, opgeslagen in `public/geo/nl-provincies.geo.json`).

---

## Het voorspellingsmodel

### Van RIVM-gegevens naar voorspellingen

De koppeling tussen Python en de webapplicatie verloopt via een JSON-bestand:

1. **Python** verwerkt de RIVM-gegevens en berekent de voorspellingen.
2. **JSON-bestand** (`data/predictions.json`) slaat de voorspellingen per datum en provincie op.
3. **JavaScript** leest dit bestand in en verwerkt de gegevens.
4. **VirusMonitor** toont de voorspellingen op de kaart en in de grafieken.

De website voert zelf geen Python-code uit; de berekeningen worden vooraf uitgevoerd en als
resultaat gepubliceerd.

### Dataverwerking (`prepare_data.py`)

De oorspronkelijke RIVM-bestanden bevatten gegevens per gemeente. Voor het onderzoek zijn deze
per provincie samengevoegd (dagtotalen per provincie), gecontroleerd op ontbrekende datums en
aangevuld met nullen. Het resultaat is een tabel van 1128 rijen (dagen) en twaalf
provinciekolommen, opgeslagen als `output/provincie_dagcijfers.csv`.

### Onderzochte methoden

Vijf voorspellingsmethoden zijn met elkaar vergeleken:

| Methode | Beschrijving |
|---|---|
| Persistence | Herhaalt de laatste bekende waarde |
| Zevendaags gemiddelde | Gemiddelde van de laatste zeven dagen |
| Seasonal Naive | Waarde van dezelfde weekdag uit de vorige week |
| Damped Trend | Recent trend, geleidelijk afgezwakt |
| LSTM | Long Short-Term Memory-neuraal netwerk (PyTorch) |

De gegevens zijn chronologisch verdeeld in een trainingsset (28 feb 2020 – 26 apr 2022,
789 dagen), validatieset (27 apr 2022 – 12 okt 2022, 169 dagen) en testset
(13 okt 2022 – 31 mrt 2023, 170 dagen). De modellen zijn vergeleken met de
Mean Absolute Error (MAE) en Root Mean Squared Error (RMSE).

### Resultaten (MAE op de testgegevens)

Gemiddelde absolute afwijking per provincie, in gemelde positieve tests:

| Model | 7 dagen | 14 dagen | 21 dagen | 28 dagen |
|---|---|---|---|---|
| Persistence | 31,11 | 34,77 | 38,32 | 41,24 |
| Zevendaags gemiddelde | 26,98 | 32,16 | 36,68 | 40,58 |
| Seasonal Naive | **22,72** | **28,43** | 33,08 | 37,21 |
| Damped Trend | 24,66 | 28,89 | **32,86** | **36,87** |
| LSTM | 30,60 | 34,54 | 39,23 | 44,83 |

### Modelkeuze

De definitieve modelkeuze is gebaseerd op de **validatiegegevens** (niet op de testgegevens,
omdat de testset anders deel zou uitmaken van het selectieproces). Op de validatiegegevens
behaalde **Damped Trend** voor alle vier de voorspellingsperioden de laagste gemiddelde
provinciale MAE:

| Voorspellingsperiode | Gemiddeldeperiode | Dempingsfactor |
|---|---|---|
| 7 dagen | 7 | 0,95 |
| 14 dagen | 7 | 0,90 |
| 21 dagen | 7 | 0,90 |
| 28 dagen | 7 | 0,90 |

Een belangrijke bevinding: het ingewikkeldere LSTM-model presteerde niet beter dan de
eenvoudigere methoden. Een complex machinelearningmodel is niet automatisch nauwkeuriger —
het heeft voldoende gegevens en goede afstemming nodig.

---

## Projectstructuur

```text
Webapp-voor-PWS/
│
├── index.html                 # Structuur van de applicatie (telefoonlayout, alle pagina's)
├── style.css                  # Vormgeving, thema's en animaties
├── home.js                    # Navigatie tussen pagina's (menu en tabbalk)
├── script.js                  # SIR-virussimulatie
├── nl-map.js                  # Interactieve kaart (SVG, zoom, vergrootglas, GeoJSON-load)
├── nl-map-data.js             # Kaartgegevens, projectie en fallback-paden
├── monitor.js                 # Dashboard, statistieken en voorspellingspagina
├── monitor-data.js            # Gegevens voor het dashboard en de statistieken
├── server.js                  # Lokale ontwikkelserver (Express)
├── package.json               # Scripts en afhankelijkheden (Node.js)
├── *.test.mjs                 # Unit-tests voor de datamodules
│
├── public/
│   └── geo/
│       └── nl-provincies.geo.json   # Provinciegrenzen (PDOK/CBS, CC-BY-4.0)
│
├── prepare_data.py            # Verwerken van de RIVM-gegevens per provincie
├── train_lstm.py              # Trainen van het LSTM-model
├── compare_models.py          # Vergelijken van de vijf voorspellingsmethoden
├── predict.py                 # Maken en opslaan van de definitieve voorspellingen
├── requirements.txt           # Benodigde Python-bibliotheken
│
├── data/
│   ├── raw/                   # Oorspronkelijke RIVM-bestanden
│   └── predictions.json       # Voorspellingen die door de website worden ingelezen
│
├── output/
│   ├── provincie_dagcijfers.csv  # Verwerkte gegevens per provincie per dag
│   ├── modelselectie.json        # Resultaten en keuze van het model
│   └── predictions.json          # Kopie van de voorspellingen
│
└── README.md
```

---

## Lokaal draaien

### Webapplicatie

```bash
git clone https://github.com/Steyn555/Webapp-voor-PWS.git
cd Webapp-voor-PWS
npm install
npm run dev
```

Open daarna `http://localhost:3000` in je browser. Je kunt `index.html` ook direct openen
of de VS Code-extensie *Live Preview* gebruiken.

### Tests en controles

```bash
npm test       # unit-tests voor kaart- en monitorgegevens
npm run lint   # syntaxcontrole van de JavaScript-bestanden
```

De controles controleren onder andere of alle twaalf provincies aanwezig zijn, of de
voorspellingen de juiste datums en periodes bevatten en of de JSON-gegevens correct
kunnen worden ingelezen.

---

## Het Python-model opnieuw uitvoeren

Om het volledige onderzoek te reproduceren:

### 1. Benodigde software

- Python 3.11
- Git
- Visual Studio Code (aanbevolen)

### 2. Virtuele omgeving aanmaken

```bash
python -m venv .venv
.\.venv\Scripts\activate    # Windows
source .venv/bin/activate   # Linux/macOS
pip install -r requirements.txt
```

### 3. Gegevens verwerken

Zorg dat de RIVM-bestanden in `data/raw/` staan en voer daarna uit:

```bash
python prepare_data.py
```

Dit maakt `output/provincie_dagcijfers.csv`.

### 4. LSTM-model trainen

```bash
python train_lstm.py
```

Instellingen van het model: sequentielengte 21 dagen, hidden size 32, één laag, dropout 0,2,
batch size 32, maximaal 200 epochs, learning rate 0,001, weight decay 0,0001 en early
stopping met patience 25. De waarden worden eerst met log(1+x) getransformeerd en met een
MinMaxScaler geschaald.

### 5. Modellen vergelijken

```bash
python compare_models.py
```

Dit berekent de resultaten van de vijf methoden op de validatie- en testgegevens en slaat de
modelkeuze op in `output/modelselectie.json`.

### 6. Voorspellingen maken

```bash
python predict.py --copy-to data/predictions.json
```

De voorspellingen worden afgerond op gehele getallen, negatieve waarden worden op nul
gezet, en het resultaat wordt direct naar het bestand gekopieerd dat de webapplicatie
inleest.

---

## Beperkingen en disclaimer

VirusMonitor is een educatief onderzoeksproject en **geen professioneel hulpmiddel** voor het
voorspellen van pandemieën.

- **Beperkte periode:** de RIVM-reeks loopt tot en met 31 maart 2023; de voorspellingen
  beginnen op 1 april 2023 en beschrijven niet de huidige verspreiding van COVID-19.
- **Gemelde tests:** het model voorspelt gemelde positieve tests, niet het werkelijke aantal
  besmettingen. Mensen die niet zijn getest ontbreken in de dataset.
- **Veranderend testbeleid:** cijfers uit verschillende pandemieperioden zijn niet altijd
  rechtstreeks met elkaar te vergelijken.
- **Niet alle factoren:** leeftijd, vaccinatiegraad, gedrag, maatregelen en nieuwe varianten
  zijn niet rechtstreeks in het model opgenomen.
- **Toenemende onzekerheid:** de voorspellingsfout groeit bij langere perioden; resultaten
  zijn schattingen, geen exacte voorspellingen.
- **Demo-onderdelen:** delen van het dashboard gebruiken gegenereerde voorbeeldgegevens,
  duidelijk gemarkeerd als demo-data.
- **Simulatie:** de SIR-simulatie is een vereenvoudiging (geen leeftijden, willekeurige
  beweging, geen incubatietijd).

---

## Over dit project

VirusMonitor is ontwikkeld als onderdeel van een profielwerkstuk (6 vwo) en combineert
verschillende vakgebieden:

- Informatica en programmeren (HTML, CSS, JavaScript, Python)
- Wiskundige modellen (SIR, reproductiegetal, tijdreeksen, MAE/RMSE)
- Epidemiologie (verspreiding, groepsimmuniteit, R-getal)
- Data-analyse en machine learning (Pandas, PyTorch, LSTM)

De repository is openbaar, zodat de broncode, de gebruikte gegevens en de resultaten van het
onderzoek door anderen bekeken en gecontroleerd kunnen worden.

---

<p align="center">
  <strong>VirusMonitor</strong>
  <br>
  <em>Van historische data naar inzicht in virusverspreiding.</em>
</p>
