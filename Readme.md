# RAJU — Responsive Automated Junction Unit

> **Offline, Privacy-Preserving Hindi Voice Assistant on Raspberry Pi**  
> Bharat AI-SoC Student Challenge | ARM Developer Labs — PS1

---

## Overview

**RAJU** is a fully offline, privacy-preserving Hindi voice assistant built for ARM-based single-board computers (Raspberry Pi 4/5). Every stage of the speech pipeline — from microphone capture to voice response — runs entirely on-device, with no cloud calls, no internet dependency, and no user data leaving the hardware.

Designed for India's 600 million Hindi-speaking population, RAJU specifically targets rural farmers, students, and homemakers who face unreliable internet connectivity and limited English proficiency. It supports 25+ Hindi intent categories spanning agriculture, pisciculture, weather, calculations, entertainment, and everyday utilities.

**Team Spark:** Maulik Parasramka · Shresth Parasramka · Arka Majumdar  
**Institution:** Heritage Institute of Technology, Kolkata — B.Tech, Electronics & Communication Engineering  
**Mentor:** Mousiki Kar

---

## Repository Structure

```
arm_project_ps1/
│
├── Readme.md                   # Information about Project
├── requirements.txt            # Information on Procedure for required libraries
│
├── code6.py                    # Main assistant — full pipeline & intent handlers
├── farming_advisor.py          # Conversational farming advisory sub-module
├── model_train.py              # Intent classifier training script
├── intent_dataset.csv          # Labelled training utterances (~2,500 rows)
│
├── models/
│   └── intent_model.pkl        # Trained Logistic Regression classifier
│
├── songs/                      # MP3 files for music playback
│
├── Vosk/                       # Vosk ASR location
│
├── crop_database.json          # Crop cultivation knowledge base
├── fish_database.json          # Pisciculture knowledge base
├── recipes.json                # Hindi recipe database
├── hindi_dictionary.json       # Hindi word meanings
├── hindi_jokes.txt             # Joke collection
├── hindi_facts.txt             # Fact collection
├── hindi_riddles.txt           # Riddle collection (Q|A format)
├── hindi_faqs.txt              # FAQ pairs (keywords|answer format)
│
├── lists.json                  # Persistent user lists (auto-created)
├── calendar.json               # Persistent calendar events (auto-created)
└── weather_data.db             # SQLite weather cache (auto-created)
```

---

## System Architecture

RAJU implements a **multi-stage sequential pipeline**:

```
Microphone (PyAudio)
        ↓
Vosk ASR  →  Raw Hindi transcript
        ↓
IndicNLP Normalizer  →  Devanagari-normalized text
        ↓
Stanza NLP  →  Lemmas (tokenize · POS · lemmatize)
        ↓
Hybrid Intent Classifier
  ├─ SentenceTransformer embedding
  └─ Logistic Regression → intent + confidence
        ↓
Domain-Specific Handler
        ↓
Piper TTS  →  WAV synthesis  →  Speaker (sounddevice)
```

---

## Files Description

### `code6.py` — Main Application

The core of RAJU. Handles the entire pipeline from audio input to spoken output. Key modules within the file:

| Module | Description |
|---|---|
| **Wake Word** | Fuzzy-matched detection of "राजू" / "raju" using `fuzz.partial_ratio` |
| **ASR** | Vosk Hindi model (`vosk-model-small-hi-0.22`) via PyAudio stream |
| **NLP** | Stanza Hindi pipeline (tokenize, POS, lemma) |
| **Intent Classifier** | SentenceTransformer embeddings + Logistic Regression; confidence threshold 0.35 |
| **Weather** | Open-Meteo API fetch → SQLite cache → Hindi date parser → response builder; auto-syncs every 6 hours when online |
| **Alarms** | Multi-alarm scheduler with 24-h time parser supporting Hindi/Hinglish/digit input; background monitor thread |
| **Timers** | Multi-timer support with thread-safe countdown; Hindi and digit duration parsing |
| **Calculator** | Hindi/English number word → operation → result, with Hindi speech output |
| **Unit Converter** | Length, weight, and time conversions via a base-unit system |
| **Crop Database** | Structured cultivation advice (sowing, soil, irrigation, nutrients, yield) from `crop_database.json` |
| **Fish Database** | Pisciculture information with a keyword gate (requires "मछली"/"fish" in query) |
| **Recipes** | Step-by-step Hindi recipe narration from `recipes.json` |
| **Dictionary** | Word meaning lookup from `hindi_dictionary.json` |
| **Jokes / Facts / Riddles** | Random selection; riddles intercept the next user turn for answer checking |
| **FAQ** | Keyword-scored FAQ matching with built-in fallback entries |
| **Music Player** | Random MP3 playback via Pygame mixer |
| **Lists** | Persistent named lists (create / add / read / remove) saved to `lists.json` |
| **Calendar** | Event scheduling and querying by date, saved to `calendar.json` |
| **DHT11 Sensor** | Reads ambient temperature and humidity from GPIO pin D4 via `adafruit_dht` |
| **GPIO LEDs** | RAJU status LED (pin 17) and Light control LED (pin 27) |
| **TTS** | Piper TTS (`hi_IN-pratham-medium`) synthesizes WAV → plays via sounddevice |

**Hybrid Intent Detection** uses a confidence gate:
- `confidence ≥ 0.35` → route to handler immediately
- `confidence < 0.35` (up to 2 times) → ask for clarification
- After 2 low-confidence turns → speak "out of scope" and sleep

---

### `farming_advisor.py` — Conversational Farming Sub-Module

A stateful, multi-turn conversational agent for personalised farming advice. Triggered by farming-related keywords and runs as an **intercepting session** inside the main loop until the conversation concludes.

Key features:
- Guides the farmer through a structured questionnaire: soil type → water availability → land size → season → target market
- Recommends optimal crops, intercropping options, crop rotation, organic tips, and yield improvement strategies from a built-in `CROP_ADVICE` knowledge base
- Handles free-form Hindi responses at each step using the shared intent classifier and NLP functions
- Gracefully exits on low-confidence or exit keywords, returning control to the main loop

---

### `model_train.py` — Intent Classifier Training

Trains the logistic regression intent classifier used at runtime.

```
intent_dataset.csv  →  SentenceTransformer embeddings
                     →  LogisticRegression (max_iter=1000)
                     →  models/intent_model.pkl
```

**Usage:**

```bash
python model_train.py
```

**Configuration:**
- `modelpath` — local path to the `paraphrase-multilingual-MiniLM-L12-v2` snapshot
- Input: `intent_dataset.csv` with columns `text` and `intent`
- Output: `./models/intent_model.pkl`

---

### `intent_dataset.csv` — Training Data

~2,500 labelled Hindi/Hinglish utterances across 25+ intent classes.

**Format:**

```csv
text,intent
समय बताओ,समय
राजू अलार्म लगाओ दस बजे,अलार्म
गेहूं की खेती कैसे करें,फसल_जानकारी
...
```

**Covered Intent Classes:** `समय`, `date`, `मौसम`, `अलार्म`, `अलार्म_बंद`, `अलार्म_स्थिति`, `टाइमर`, `टाइमर_बंद`, `टाइमर_स्थिति`, `लाइट`, `जोक`, `तथ्य`, `पहेली`, `शब्दकोश`, `रेसिपी`, `फसल_जानकारी`, `मछली_जानकारी`, `farming_advice`, `संगीत`, `calc`, `unit_convert`, `faq`, `परिचय`, `उमस`, `list_create`, `list_add`, `list_read`, `list_remove`, `calendar_add`, `calendar_today`, `calendar_date_query`, `exit`, `none`

---

## Supported Intents (25+)

| Intent | Example Phrase | Handler |
|---|---|---|
| Time | "राजू समय बताओ" | Speaks current HH:MM |
| Date | "आज की तारीख बताओ" | Speaks Hindi weekday + date |
| Weather | "कल का मौसम बताओ" | Hindi date parse → SQLite lookup |
| Alarm Set | "दस बजे का अलार्म लगाओ" | Multi-strategy time parser → thread |
| Alarm Cancel | "अलार्म बंद करो" | Cancel by ID or all |
| Alarm Status | "कौन से अलार्म लगे हैं" | Lists active alarms |
| Timer | "पांच मिनट का टाइमर लगाओ" | Hindi/digit duration → countdown |
| Timer Cancel | "टाइमर बंद करो" | Cancel by ID or all |
| Timer Status | "टाइमर कितना बचा है" | Remaining time per timer |
| Light | "लाइट चालू करो / बंद करो" | GPIO pin 27 HIGH/LOW |
| Calculator | "पांच गुना छह कितना होता है" | Hindi math → spoken answer |
| Unit Convert | "5 किलोग्राम को ग्राम में बदलो" | Length / weight / time |
| Crop Info | "गेहूं की खेती कैसे करें" | Structured DB lookup |
| Fish Info | "रोहू मछली के बारे में बताओ" | Keyword-gated DB lookup |
| Farming Advice | "खेती की सलाह दो" | Multi-turn conversational session |
| Recipe | "पालक पनीर की रेसिपी बताओ" | Step-by-step narration |
| Dictionary | "पारदर्शिता का मतलब क्या है" | JSON dictionary lookup |
| Joke | "कोई जोक सुनाओ" | Random selection from file |
| Fact | "कोई रोचक तथ्य बताओ" | Random selection from file |
| Riddle | "पहेली सुनाओ" | Q→wait for answer→reveal |
| FAQ | "तुम कौन हो / इंटरनेट लगता है क्या" | Keyword-scored FAQ match |
| Music | "गाना चलाओ / बंद करो" | Pygame MP3 playback |
| Lists | "खरीदारी सूची बनाओ" | Persistent JSON-backed lists |
| Calendar | "कल मीटिंग है — जोड़ दो" | Date-keyed event storage |
| Humidity | "तापमान कितना है" | DHT11 sensor read via GPIO |
| Introduction | "राजू अपना परिचय दो" | Capability overview |

---

## Hardware Requirements

| Component | Details |
|---|---|
| SBC | Raspberry Pi 4 or 5 (ARM Cortex-A72 / A76) |
| OS | Raspberry Pi OS (Linux, 64-bit recommended) |
| Microphone | USB microphone (device index configurable in code) |
| Speaker | 3.5mm audio output (BCM2835 headphone jack) |
| DHT11 Sensor | Connected to GPIO D4 (optional — for humidity intent) |
| LEDs | RAJU status LED → GPIO 17; Light LED → GPIO 27 |
| Storage | ≥16 GB microSD (models and databases are several GB) |

---

## Software Requirements & Installation

### Python Dependencies

```bash
pip install \
  vosk \
  pyaudio \
  sounddevice \
  soundfile \
  pygame \
  stanza \
  sentence-transformers \
  scikit-learn \
  joblib \
  indicnlp \
  fuzzywuzzy python-Levenshtein \
  adafruit-circuitpython-dht \
  RPi.GPIO \
  piper-tts \
  numpy
```

### External Models (download separately)

| Model | Purpose | Path |
|---|---|---|
| `vosk-model-small-hi-0.22` | Hindi ASR | `/home/raspi/arm_project_12/Vosk/` |
| `paraphrase-multilingual-MiniLM-L12-v2` | Sentence embeddings | HuggingFace cache |
| `hi_IN-pratham-medium.onnx` | Piper Hindi TTS | `/home/raspi/arm_project_12/models/hi_IN/` |
| Stanza Hindi resources | NLP | `/home/raspi/stanza_resources` |
| Indic NLP resources | Devanagari normalization | `/home/raspi/indic-nlp-library` |

### Configure Paths

Before running, update the following constants in `code6.py` to match your installation:

```python
MODEL_PATH       = "/path/to/vosk-model-small-hi-0.22"
modelpath        = "/path/to/paraphrase-multilingual-MiniLM-L12-v2/snapshots/..."
PIPER_MODEL      = "/path/to/hi_IN-pratham-medium.onnx"
PIPER_CONFIG     = "/path/to/hi_IN-pratham-medium.onnx.json"
stanza_dir       = "/path/to/stanza_resources"
INDIC_NLP_RESOURCES = "/path/to/indic-nlp-library"
SONG_FOLDER      = "/path/to/songs"
```

Also update audio device indices if needed:

```python
input_device_index = 5   # USB microphone index
sd.default.device  = (2, 0)  # (input, output) device indices
```

---

## Running the Project

### Step 1: Train the Intent Classifier

```bash
python model_train.py
```

This reads `intent_dataset.csv`, generates sentence embeddings, trains the logistic regression model, and saves it to `./models/intent_model.pkl`.

### Step 2: Start the Assistant

```bash
python code6.py
```

On startup, RAJU loads all databases and models, performs an optional weather sync (if online), and enters the listening loop. Say **"राजू"** to wake it up.

---

## Wake Word & Conversation Flow

```
[Idle / Sleeping]
      ↓
  Say "राजू"
      ↓
[Awake — LED ON]  ←─ 8-second timeout without input
      ↓
  Speak a command
      ↓
[ASR → NLP → Intent]
      ↓
  Handler responds in Hindi
      ↓
[Back to Awake state]
```

- Timeout resets the assistant to sleep mode automatically.
- Low-confidence commands trigger a clarification prompt (up to 2 times before out-of-scope).
- The riddle flow and farming advisor session **intercept** the main loop until complete.

---

## Weather Module

RAJU fetches 14-day forecasts from the **Open-Meteo API** (free, no key required) when internet is available and caches them in a local SQLite database (`weather_data.db`). All offline responses are served from the cache.

**Configuration (in `code6.py`):**

```python
WEATHER_LATITUDE  = 28.6139   # Delhi (change to your city)
WEATHER_LONGITUDE = 77.2090
WEATHER_LOCATION  = "Delhi"
```

The background `WeatherSyncService` thread re-syncs every 6 hours when online.

---

## Data Files

### `hindi_dictionary.json`
JSON object keyed by Hindi word (e.g., `प्यार`), each containing:

meaning (concise Hindi definition as a string)

Structure:

Key → Hindi word in Devanagari
Value → Short, clear Hindi meaning (voice-friendly)
Example:
{
  `प्यार`: `एक गहरी भावना जो किसी के प्रति स्नेह और लगाव को दर्शाती है`,
  `ञान`: `किसी विषय के बारे में जानकारी या समझ`
}
Used by the शब्दकोश intent handler for fast, offline word lookup.

### `crop_database.json`

JSON object keyed by Hindi crop name (e.g., `"गेहूं"`), each containing:
`crop_type`, `sowing_period`, `harvesting_period`, `suitable_soil`, `watering`, `spacing`, `nutrients`, `intercropping`, `crop_rotation`, `yield`, `tips`

### `fish_database.json`

JSON object keyed by Hindi fish name (e.g., `"रोहू"`), each containing:
`english_name`, `fish_type`, `water_requirements`, `stocking_density`, `food_requirements`, `growth_cycle`, `polyculture_compatible`, `yield_potential`, `market_size`, `yield_improvement_tips`, `special_features`, `tips`

### `recipes.json`

JSON object keyed by dish name (e.g., `"पालक पनीर"`), each containing:
`servings`, `prep_time`, `cook_time`, `ingredients` (list), `steps` (list), `tips`

### `hindi_riddles.txt`

One riddle per line in the format:
```
पहेली प्रश्न? उत्तर: सही जवाब
```

### `hindi_faqs.txt`

One FAQ per line, pipe-separated:
```
keyword1,keyword2,phrase|Full Hindi answer text here.
```

---

## Key Design Decisions

**Fully Offline:** No component requires internet for its primary function. Weather uses a pre-fetched cache; everything else is entirely local.

**Confidence-Gated ML:** The intent classifier only routes confidently (≥ 0.35). Ambiguous inputs trigger clarification rather than wrong actions — critical in voice-first UIs.

**Fish Keyword Gate:** Fish database queries require an explicit fish keyword ("मछली", "fish", "machli") to avoid false triggers from crop names that overlap with fish names (e.g., "rohu").

**Thread Safety:** Alarms and timers run in daemon threads with `threading.Lock()` guards on all shared state mutations.

**Multi-Strategy Number Parsing:** The alarm time parser (`extract_alarm_time`) implements three independent strategies — baj-kar separator, digit scan, and word scan — to handle the wide variation in how spoken time is transcribed by Vosk.

**State Machine for Riddles:** When a riddle is active, the main loop intercepts all speech as a riddle answer before any NLP or intent classification runs, preventing misclassification.

---

## Performance

| Metric | Value |
|---|---|
| End-to-end latency (Pi 4) | < 2 seconds |
| Intent classes | 25+ |
| Training utterances | ~2,500 |
| ASR model | Vosk small-hi (compact, CPU-only) |
| TTS | Piper (natural-sounding, offline) |
| Weather cache | 14 days, SQLite |

---

## Known Limitations

- GPIO and DHT11 imports will fail on non-Linux platforms. The DHT availability check (`DHT_AVAILABLE`) guards this at runtime.
- The Vosk small Hindi model may misrecognize uncommon proper nouns or heavily accented speech.
- Music playback requires `.mp3` files to be present in `SONG_FOLDER`.
- Calendar and list extraction uses simple word-index heuristics; complex phrasing may not parse correctly.
- Weather is only available for the configured city — there is no multi-city support.

---