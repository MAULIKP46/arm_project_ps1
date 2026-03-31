import os
import json
import time
import datetime
import pyaudio
import stanza
import threading
import random
from vosk import Model, KaldiRecognizer
from fuzzywuzzy import fuzz
from indicnlp import common
from indicnlp.normalize.indic_normalize import DevanagariNormalizer
from sentence_transformers import SentenceTransformer
import joblib
import numpy as np
import re
import wave
import sounddevice as sd
import soundfile as sf
from piper import PiperVoice
import pygame
from farming_advisor import FarmingAdvisor, FARMING_INITIATION_WORDS
import logging
import socket
import sqlite3
import urllib.request
from datetime import timedelta
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Dict, Any, List
import audioop
import sys as _sys
import RPi.GPIO as GPIO
import board
import adafruit_dht

# LED Pins
RAJU_LED = 17
LIGHT_LED = 27

GPIO.setmode(GPIO.BCM)
GPIO.setup(RAJU_LED, GPIO.OUT)
GPIO.setup(LIGHT_LED, GPIO.OUT)

GPIO.output(RAJU_LED, GPIO.LOW)
GPIO.output(LIGHT_LED, GPIO.LOW)
#DHT Sensor
import sys as _sys
if _sys.platform == "win32":
    DHT_AVAILABLE = False
else:
    try:
        import adafruit_dht
        import board
        DHT_AVAILABLE = True
    except ImportError:
        DHT_AVAILABLE = False
if DHT_AVAILABLE:
    dht_sensor = adafruit_dht.DHT11(board.D4)
else:
    dht_sensor = None

os.environ["OMP_NUM_THREADS"] = "1"
os.environ['SDL_AUDIODRIVER'] = 'alsa'
os.environ['AUDIODEV'] = 'hw:0,0'
pygame.mixer.init()

# ===================== BASIC SETUP =====================

# Indic NLP (adjust path for Pi)
INDIC_NLP_RESOURCES = "/home/raspi/indic-nlp-library"
common.set_resources_path(INDIC_NLP_RESOURCES)
normalizer = DevanagariNormalizer()

SONG_FOLDER=r"/home/raspi/arm_project_12/songs"

# ===================== INTRODUCTION =====================

INTRODUCTION_RESPONSES = [
    "नमस्ते! मेरा नाम राजू है। मैं एक हिंदी ऑफलाइन वॉयस असिस्टेंट हूँ। "
    "मैं बिना इंटरनेट के भी आपकी मदद कर सकता हूँ। "
    "मैं ये काम कर सकता हूँ: "
    "समय और तारीख बताना, "
    "मौसम की जानकारी देना, "
    "अलार्म और टाइमर लगाना, "
    "गाना बजाना, "
    "जोक और पहेली सुनाना, "
    "रेसिपी बताना, "
    "खेती की सलाह देना, "
    "फसल और मछली की जानकारी देना, "
    "और बहुत कुछ।",

    "हैलो! मैं राजू हूँ, आपका हिंदी वॉयस असिस्टेंट। "
    "मैं पूरी तरह ऑफलाइन काम करता हूँ, इसलिए बिना नेट के भी मैं आपके काम आता हूँ। "
    "मैं समय, तारीख, मौसम बता सकता हूँ। "
    "अलार्म और टाइमर सेट कर सकता हूँ। "
    "गाने चला सकता हूँ, जोक और पहेली सुना सकता हूँ। "
    "रेसिपी, फसल जानकारी, और खेती की सलाह भी दे सकता हूँ। "
    "बताइए, मैं आपकी क्या सहायता करूँ?",
]

def handle_introduction():
    """Speaks a self-introduction describing the assistant and its key features."""
    print("👋 INTRODUCTION INTENT TRIGGERED!")
    response = random.choice(INTRODUCTION_RESPONSES)
    speak_hindi(response)

# ===================== WEATHER MODULE =====================

# ── Hindi display mappings ────────────────────────────────────────────────────
WEATHER_HINDI = {
    "clear": "साफ़ आसमान", "sunny": "धूप", "partly_cloudy": "हल्के बादल",
    "cloudy": "बादल", "fog": "कोहरा", "light_rain": "हल्की बारिश",
    "rain": "बारिश", "heavy_rain": "तेज़ बारिश", "thunderstorm": "आंधी-तूफ़ान",
    "snow": "बर्फ़बारी", "unknown": "जानकारी नहीं",
}

WEATHER_DAY_NAMES  = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
WEATHER_MONTH_NAMES = ["जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून",
                       "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]

# Relative & weekday date keywords (used only inside weather parsing)
_WEATHER_RELATIVE = {"आज": 0, "today": 0, "कल": 1, "tomorrow": 1, "परसों": 2}
_WEATHER_WEEKDAYS = {"सोमवार": 0, "मंगलवार": 1, "बुधवार": 2, "गुरुवार": 3,
                     "शुक्रवार": 4, "शनिवार": 5, "रविवार": 6}
_WEATHER_MONTHS   = {"जनवरी": 1, "फरवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5,
                     "जून": 6, "जुलाई": 7, "अगस्त": 8, "सितंबर": 9,
                     "अक्टूबर": 10, "नवंबर": 11, "दिसंबर": 12}

# ── Location config (change for your city) ───────────────────────────────────
WEATHER_LATITUDE  = 28.6139   # Delhi
WEATHER_LONGITUDE = 77.2090
WEATHER_LOCATION  = "Delhi"

# ── Data class ───────────────────────────────────────────────────────────────
@dataclass
class WeatherData:
    date: str
    location: str
    temp_min: float
    temp_max: float
    humidity: int
    condition: str
    condition_hindi: str
    precipitation: float
    wind_speed: float

# ── SQLite database ───────────────────────────────────────────────────────────
class WeatherDB:
    def __init__(self, db_path: str = "weather_data.db"):
        self.db_path = db_path
        self._init()

    def _init(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS weather (
                    date TEXT, location TEXT, temp_min REAL, temp_max REAL,
                    humidity INT, condition TEXT, condition_hindi TEXT,
                    precipitation REAL, wind_speed REAL,
                    PRIMARY KEY (date, location))
            """)

    def save(self, data: list) -> int:
        count = 0
        with sqlite3.connect(self.db_path) as conn:
            for w in data:
                conn.execute(
                    "INSERT OR REPLACE INTO weather VALUES (?,?,?,?,?,?,?,?,?)",
                    (w.date, w.location, w.temp_min, w.temp_max, w.humidity,
                     w.condition, w.condition_hindi, w.precipitation, w.wind_speed))
                count += 1
        return count

    def get(self, date: str, location: str = None):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if location:
                row = conn.execute(
                    "SELECT * FROM weather WHERE date=? AND location=?",
                    (date, location)).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM weather WHERE date=?", (date,)).fetchone()
            if row:
                return WeatherData(**dict(row))
        return None

    def cleanup(self, days: int = 60):
        from datetime import datetime as _dt
        cutoff = (_dt.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM weather WHERE date < ?", (cutoff,))

# ── Network helper ────────────────────────────────────────────────────────────
def is_online(timeout: float = 3.0) -> bool:
    for host in ["8.8.8.8", "1.1.1.1"]:
        try:
            socket.setdefaulttimeout(timeout)
            socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect((host, 53))
            return True
        except Exception:
            continue
    return False

# ── Open-Meteo API fetch (free, no key) ──────────────────────────────────────
def fetch_weather(lat: float, lon: float, location: str, days: int = 14) -> list:
    url = (f"https://api.open-meteo.com/v1/forecast?"
           f"latitude={lat}&longitude={lon}"
           f"&daily=weather_code,temperature_2m_max,temperature_2m_min,"
           f"precipitation_sum,wind_speed_10m_max,relative_humidity_2m_max"
           f"&timezone=auto&forecast_days={days}")
    CODE_MAP = {0: "clear", 1: "clear", 2: "partly_cloudy", 3: "cloudy",
                45: "fog", 51: "light_rain", 61: "rain", 65: "heavy_rain",
                71: "snow", 95: "thunderstorm"}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "RajuAssistant/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
    except Exception as e:
        logger.error(f"Weather API error: {e}")
        return []
    results = []
    daily = data.get("daily", {})
    for i, date in enumerate(daily.get("time", [])):
        code = daily.get("weather_code", [0])[i] or 0
        cond = CODE_MAP.get(code, "unknown")
        results.append(WeatherData(
            date=date, location=location,
            temp_min=daily.get("temperature_2m_min", [0])[i] or 0,
            temp_max=daily.get("temperature_2m_max", [0])[i] or 0,
            humidity=daily.get("relative_humidity_2m_max", [0])[i] or 0,
            condition=cond,
            condition_hindi=WEATHER_HINDI.get(cond, "जानकारी नहीं"),
            precipitation=daily.get("precipitation_sum", [0])[i] or 0,
            wind_speed=daily.get("wind_speed_10m_max", [0])[i] or 0,
        ))
    return results

# ── Auto-sync background service ─────────────────────────────────────────────
class WeatherSyncService:
    def __init__(self, lat: float, lon: float, location: str, db: WeatherDB):
        self.lat, self.lon, self.location = lat, lon, location
        self.db = db
        self._running = False
        self._thread = None
        self._last_sync = None

    def sync_now(self) -> dict:
        if not is_online():
            logger.warning("Weather sync: no internet")
            return {"status": "offline"}
        logger.info("Syncing weather data…")
        data = fetch_weather(self.lat, self.lon, self.location)
        if data:
            count = self.db.save(data)
            self.db.cleanup()
            from datetime import datetime as _dt
            self._last_sync = _dt.now()
            logger.info(f"Weather: synced {count} days")
            return {"status": "success", "records": count}
        return {"status": "error"}

    def _loop(self):
        was_online = False
        while self._running:
            online = is_online()
            if online and (not was_online or self._should_sync()):
                self.sync_now()
            was_online = online
            time.sleep(60)

    def _should_sync(self) -> bool:
        if not self._last_sync:
            return True
        from datetime import datetime as _dt
        return (_dt.now() - self._last_sync).total_seconds() > 6 * 3600

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info("Weather auto-sync started (WiFi connect + every 6 hours)")

    def stop(self):
        self._running = False

# ── Hindi date parser ─────────────────────────────────────────────────────────
def parse_weather_date(text: str):
    """Return a datetime for a weather-related Hindi date phrase, or None."""
    from datetime import datetime as _dt
    text_l = text.lower()
    today = _dt.now().replace(hour=0, minute=0, second=0, microsecond=0)

    for kw, off in _WEATHER_RELATIVE.items():
        if kw in text_l:
            return today + timedelta(days=off)

    for day_name, wd in _WEATHER_WEEKDAYS.items():
        if day_name in text:
            diff = wd - today.weekday()
            if diff <= 0:
                diff += 7
            return today + timedelta(days=diff)

    for month_name, num in _WEATHER_MONTHS.items():
        if month_name in text:
            m = re.search(r"(\d{1,2})\s*" + month_name, text)
            if m:
                return _dt(today.year, num, int(m.group(1)))

    return None

# ── Response builder ─────────────────────────────────────────────────────────
def get_weather_response(query: str, db: WeatherDB, location: str) -> str:
    """Build a Hindi weather response string for a query."""
    from datetime import datetime as _dt
    import datetime as _datetime
    target = parse_weather_date(query) or _dt.now()
    date_str = target.strftime("%Y-%m-%d")
    weather = db.get(date_str, location)

    if not weather:
        return "माफ़ कीजिए, इस दिन के मौसम की जानकारी उपलब्ध नहीं है।"

    today = _dt.now().date()
    t = target.date()
    if t == today:
        ref = "आज"
    elif t == today + _datetime.timedelta(days=1):
        ref = "कल"
    elif t == today + _datetime.timedelta(days=2):
        ref = "परसों"
    else:
        ref = f"{WEATHER_DAY_NAMES[t.weekday()]}, {t.day} {WEATHER_MONTH_NAMES[t.month-1]}"

    resp = f"{ref} {location} में मौसम की जानकारी । "
    resp += f"तापमान {weather.temp_min:.0f} से {weather.temp_max:.0f} डिग्री के बीच रहेगा।"
    if weather.humidity > 60:
        resp += f" नमी {weather.humidity}% रहेगी।"
    if weather.precipitation > 2:
        resp += " बारिश की संभावना है।"
    return resp

# ── Intent handler (called from main loop) ───────────────────────────────────
def handle_weather_intent(text: str):
    """Speak a weather answer for the given query text."""
    response = get_weather_response(text, weather_db, WEATHER_LOCATION)
    speak_hindi(response)

# ─────────────────────────────────────────────────────────────────────────────

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)

# ===================== PIPER TTS SETUP =====================
import platform as _plat

PIPER_MODEL  = "/home/raspi/arm_project_12/models/hi_IN/hi_IN-pratham-medium.onnx"
PIPER_CONFIG = "/home/raspi/arm_project_12/models/hi_IN/hi_IN-pratham-medium.onnx.json"
PIPER_TEMP   = "/tmp/raju_speech.wav"

print("🔊 Loading Piper Hindi TTS voice model...")
_piper_voice = PiperVoice.load(PIPER_MODEL, config_path=PIPER_CONFIG, use_cuda=False)
print(f"✅ Piper TTS ready. (sample_rate={_piper_voice.config.sample_rate}Hz)")

import platform
print("🧠 Loading Hindi NLP...")
stanza_dir = r"/home/raspi/stanza_resources"
nlp = stanza.Pipeline(
    lang='hi',
    processors='tokenize,pos,lemma',
    dir=stanza_dir,
    download_method=None,   
    verbose=False
)


# ===================== WAKE WORD =====================

WAKE_WORDS = [
    "राजू", "राजु", "राजू जी", "राजु जी",
    "raju", "raju ji"
]

assistant_awake = False
last_wake_time = 0
WAKE_TIMEOUT = 8  # seconds

LOW_CONF_LIMIT = 2
low_conf_count = 0
awaiting_clarification = False
CLARIFY_PROMPT = "माफ़ कीजिए, मैं समझ नहीं पाया। कृपया थोड़ा साफ़ बोलिए।"
OUT_OF_SCOPE = "माफ़ कीजिए, यह मेरी क्षमता से बाहर है।"


# ===================== INTENT DEFINITIONS =====================

EXIT_WORDS = ["रुक", "बंद", "शुक्रिया", "धन्यवाद"]

# ===================== HELPER FUNCTIONS =====================

def speak_hindi(text: str):
    """
    Speak Hindi text using Piper TTS v1.4.1 (OHF-voice build).
    Uses synthesize_wav() + soundfile + sounddevice — confirmed working.
    Fully offline, no cloud dependency.
    """
    if not text or not text.strip():
        return

    print(f"🤖 Assistant: {text}")

    try:
        # synthesize_wav writes a complete WAV file including headers
        with wave.open(PIPER_TEMP, "wb") as wav_file:
            _piper_voice.synthesize_wav(text, wav_file)

        # soundfile reads WAV correctly without any header issues
        data, fs = sf.read(PIPER_TEMP, dtype="float32")
        sd.play(data, fs)
        sd.wait()
        
    except Exception:
        pass
"""
def speak_hindi(text):
    print(f"🤖 Assistant: {text}")
    with open("input.txt", "w", encoding="utf-8") as f:
        f.write(text)

    os.system("espeak-ng -v hi -f input.txt")
"""
def is_wake_word(text):
    for w in WAKE_WORDS:
        if fuzz.partial_ratio(text, w) > 80:
            return True
    return False

def analyze_text(text):
    doc = nlp(text)
    return [w.lemma for s in doc.sentences for w in s.words]

def detect_action(lemmas):
    if any(x in lemmas for x in ["बंद", "ऑफ"]):
        return "OFF"
    if any(x in lemmas for x in ["चालू", "ऑन", "जला"]):
        return "ON"
    return None

# ===================== CROP DATABASE FUNCTIONALITY =====================

# Load crop database from file
CROP_DATABASE_FILE = "crop_database.json"
crop_database = {}

def load_crop_database():
    """Load crop information database from JSON file"""
    global crop_database
    try:
        with open(CROP_DATABASE_FILE, 'r', encoding='utf-8') as f:
            crop_database = json.load(f)
        print(f"✅ Loaded {len(crop_database)} crops in database from {CROP_DATABASE_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {CROP_DATABASE_FILE} not found. Crop database functionality will not work.")
        crop_database = {}
    except json.JSONDecodeError:
        print(f"⚠️ Warning: {CROP_DATABASE_FILE} is not valid JSON. Crop database functionality will not work.")
        crop_database = {}

def extract_crop_name_from_query(text):
    """
    Extract the crop name user wants information about.
    Handles patterns like:
    - "गेहूं के बारे में बताओ"
    - "धान की खेती कैसे करें"
    - "मक्का की जानकारी दो"
    - "wheat ka bare meh batao"
    """
    # Create a mapping of English/Hindi variations to standard Hindi names
    crop_mappings = {
        # Wheat variations
        "गेहूं": "गेहूं",
        "गेहु": "गेहूं",
        "wheat": "गेहूं",
        "gehun": "गेहूं",
        "gehu": "गेहूं",
        
        # Rice/Paddy variations
        "धान": "धान",
        "चावल": "धान",
        "rice": "धान",
        "paddy": "धान",
        "dhan": "धान",
        "chawal": "धान",
        
        # Maize/Corn variations
        "मक्का": "मक्का",
        "मकई": "मक्का",
        "corn": "मक्का",
        "maize": "मक्का",
        "makka": "मक्का",
        "makai": "मक्का",
        
        # Chickpea variations
        "चना": "चना",
        "छोला": "चना",
        "chickpea": "चना",
        "gram": "चना",
        "chana": "चना",
        "chhola": "चना",
        
        # Soybean variations
        "सोयाबीन": "सोयाबीन",
        "सोया": "सोयाबीन",
        "soybean": "सोयाबीन",
        "soya": "सोयाबीन",
        "soyabean": "सोयाबीन",
        
        # Potato variations
        "आलू": "आलू",
        "आलु": "आलू",
        "potato": "आलू",
        "aalu": "आलू",
        "alu": "आलू",
        
        # Onion variations
        "प्याज": "प्याज",
        "प्याज़": "प्याज",
        "onion": "प्याज",
        "pyaj": "प्याज",
        "pyaaz": "प्याज",
        
        # Tomato variations
        "टमाटर": "टमाटर",
        "tamatar": "टमाटर",
        "tomato": "टमाटर",
        
        # Green gram/Mung variations
        "मूंग": "मूंग",
        "मूंगदाल": "मूंग",
        "moong": "मूंग",
        "mung": "मूंग",
        "green gram": "मूंग",
        
        # Mustard variations
        "सरसों": "सरसों",
        "sarson": "सरसों",
        "mustard": "सरसों",
        "राई": "सरसों"
    }
    
    # Search for crop name in the query
    text_lower = text.lower()
    
    for crop_variant, standard_name in crop_mappings.items():
        if crop_variant.lower() in text_lower:
            return standard_name
    
    return None

def format_crop_information(crop_data, crop_name):
    """
    Format crop information in a natural, spoken Hindi format.
    Returns a detailed but concise response.
    """
    response_parts = []
    
    # Introduction
    response_parts.append(f"{crop_name} की जानकारी:")
    
    # Crop type and season
    response_parts.append(f"यह एक {crop_data['crop_type']} है।")
    
    # Sowing and harvesting
    response_parts.append(f"बुवाई का समय: {crop_data['sowing_period']}।")
    response_parts.append(f"कटाई का समय: {crop_data['harvesting_period']}।")
    
    # Soil requirement
    response_parts.append(f"उपयुक्त मिट्टी: {crop_data['suitable_soil']}।")
    
    # Watering
    if 'watering' in crop_data:
        watering = crop_data['watering']
        response_parts.append(f"सिंचाई: {watering['frequency']}। महत्वपूर्ण अवस्थाएं: {watering['critical_stages']}।")
    
    # Spacing
    if 'spacing' in crop_data:
        spacing = crop_data['spacing']
        response_parts.append(f"पंक्ति से पंक्ति की दूरी: {spacing['row_to_row']}। पौधे से पौधे की दूरी: {spacing['plant_to_plant']}।")
    
    # Nutrients - simplified for speech
    if 'nutrients' in crop_data:
        nutrients = crop_data['nutrients']
        response_parts.append(f"उर्वरक: नाइट्रोजन {nutrients['nitrogen']}, फास्फोरस {nutrients['phosphorus']}, पोटाश {nutrients['potassium']}।")
        if 'organic' in nutrients:
            response_parts.append(f"जैविक खाद: {nutrients['organic']}।")
    
    # Intercropping - mention first 2-3 options
    if 'intercropping' in crop_data and len(crop_data['intercropping']) > 0:
        inter_crops = ", ".join(crop_data['intercropping'][:3])
        response_parts.append(f"साथ में उगा सकते हैं: {inter_crops}।")
    
    # Crop rotation - mention first 2 options
    if 'crop_rotation' in crop_data and len(crop_data['crop_rotation']) > 0:
        rotation = ", ".join(crop_data['crop_rotation'][:2])
        response_parts.append(f"फसल चक्र: {rotation}।")
    
    # Expected yield
    if 'yield' in crop_data:
        response_parts.append(f"उपज: {crop_data['yield']}।")
    
    # Important tip
    if 'tips' in crop_data:
        response_parts.append(f"महत्वपूर्ण सुझाव: {crop_data['tips']}")
    
    return " ".join(response_parts)

def handle_crop_database_query(text):
    """
    Handle crop database queries.
    Extract crop name and provide detailed agricultural information.
    """
    crop_name = extract_crop_name_from_query(text)
    
    if not crop_name:
        speak_hindi("माफ़ कीजिए, मुझे फसल का नाम समझ नहीं आया। कृपया फिर से पूछें।")
        return
    
    print(f"🌾 Crop database query for: '{crop_name}'")
    
    if crop_name not in crop_database:
        speak_hindi(f"माफ़ कीजिए, '{crop_name}' की जानकारी मेरे डेटाबेस में नहीं है।")
        print(f"❌ Crop '{crop_name}' not found in database")
        return
    
    crop_data = crop_database[crop_name]
    response = format_crop_information(crop_data, crop_name)
    
    # Split response into manageable chunks for speaking
    # Split at sentence boundaries (periods) to avoid too long speech
    sentences = response.split("।")
    
    for i, sentence in enumerate(sentences):
        if sentence.strip():
            speak_hindi(sentence.strip() + "।")
            if i < len(sentences) - 1:
                time.sleep(0.3)  # Small pause between sentences
    
    print(f"✅ Provided information about: {crop_name}")

# ===================== PISCICULTURE DATABASE FUNCTIONALITY =====================

# Load fish/pisciculture database from file
FISH_DATABASE_FILE = "fish_database.json"
fish_database = {}

def load_fish_database():
    """Load fish/pisciculture information database from JSON file"""
    global fish_database
    try:
        with open(FISH_DATABASE_FILE, 'r', encoding='utf-8') as f:
            fish_database = json.load(f)
        print(f"✅ Loaded {len(fish_database)} fish species in database from {FISH_DATABASE_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {FISH_DATABASE_FILE} not found. Fish database functionality will not work.")
        fish_database = {}
    except json.JSONDecodeError:
        print(f"⚠️ Warning: {FISH_DATABASE_FILE} is not valid JSON. Fish database functionality will not work.")
        fish_database = {}

# ── Fish keyword gate ─────────────────────────────────────────────────────
# These words MUST be present in the command for fish DB to be triggered.
FISH_GATE_KEYWORDS = ["machli", "machhli", "fish", "मछली", "मच्छली"]
def extract_fish_name_from_query(text):
    """
    Extract the fish name user wants information about.
    IMPORTANT: Returns None immediately if none of the FISH_GATE_KEYWORDS
    (machli / machhli / fish / मछली) are present in the command.
    This prevents fish names that also appear in crop contexts (e.g. 'rohu')
    from accidentally triggering the fish database.

    Handles patterns like:
    - "रोहू मछली के बारे में बताओ"   ✅ (has मछली)
    - "rohu machli ke bare mein batao" ✅ (has machli)
    - "rohu fish ke bare mein batao"   ✅ (has fish)
    - "रोहू के बारे में बताओ"          ❌ (no fish keyword → returns None)
    - "rohu ke bare mein batao"        ❌ (no fish keyword → returns None)
    """
    text_lower = text.lower()

    # ── MANDATORY GATE: fish keyword must be present ──────────────────────
    if not any(kw in text_lower for kw in FISH_GATE_KEYWORDS):
        print(f"🚫 Fish gate: no fish keyword in '{text}' → skipping fish DB")
        return None

    # Create a mapping of English/Hindi variations to standard Hindi names
    fish_mappings = {
        # Rohu variations
        "रोहू": "रोहू",
        "रोहु": "रोहू",
        "rohu": "रोहू",

        # Catla variations
        "कतला": "कतला",
        "कटला": "कतला",
        "catla": "कतला",
        "katla": "कतला",

        # Mrigal variations
        "मृगल": "मृगल",
        "मिरगल": "मृगल",
        "mrigal": "मृगल",
        "mirgal": "मृगल",

        # Prawn/Shrimp variations
        "झींगा": "झींगा",
        "झिंगा": "झींगा",
        "प्रॉन": "झींगा",
        "प्रान": "झींगा",
        "prawn": "झींगा",
        "shrimp": "झींगा",
        "jhinga": "झींगा",
        "jhenga": "झींगा",

        # Silver Carp variations
        "सिल्वर": "सिल्वर_कार्प",
        "सिल्वर कार्प": "सिल्वर_कार्प",
        "सिल्वर_कार्प": "सिल्वर_कार्प",
        "silver carp": "सिल्वर_कार्प",
        "silver": "सिल्वर_कार्प",

        # Grass Carp variations
        "ग्रास": "ग्रास_कार्प",
        "ग्रास कार्प": "ग्रास_कार्प",
        "ग्रास_कार्प": "ग्रास_कार्प",
        "grass carp": "ग्रास_कार्प",
        "grass": "ग्रास_कार्प",

        # Common Carp variations
        "कॉमन": "कॉमन_कार्प",
        "कॉमन कार्प": "कॉमन_कार्प",
        "कॉमन_कार्प": "कॉमन_कार्प",
        "common carp": "कॉमन_कार्प",
        "common": "कॉमन_कार्प",

        # Pangasius variations
        "पंगास": "पंगास",
        "पंगासियस": "पंगास",
        "pangas": "पंगास",
        "pangasius": "पंगास",
        "पांगास": "पंगास"
    }

    # Search for fish name in the query
    for fish_variant, standard_name in fish_mappings.items():
        if fish_variant.lower() in text_lower:
            return standard_name

    return None
def format_fish_information(fish_data, fish_name):
    """
    Format fish information in a natural, spoken Hindi format.
    Returns a detailed but concise response suitable for speech.
    """
    response_parts = []
    
    # Introduction
    response_parts.append(f"{fish_name} मछली की जानकारी:")
    
    # Basic info
    response_parts.append(f"अंग्रेजी में {fish_data['english_name']} कहते हैं।")
    response_parts.append(f"यह {fish_data['fish_type']} है।")
    
    # Water requirements - simplified
    if 'water_requirements' in fish_data:
        water = fish_data['water_requirements']
        response_parts.append(f"पानी का तापमान: {water['temperature']}।")
        response_parts.append(f"पानी का pH: {water['ph']}।")
        response_parts.append(f"तालाब की गहराई: {water['water_depth']}।")
    
    # Stocking density
    if 'stocking_density' in fish_data:
        stocking = fish_data['stocking_density']
        if 'fingerlings' in stocking:
            response_parts.append(f"बीज मछली डालने की संख्या: {stocking['fingerlings']}।")
    
    # Food requirements - simplified
    if 'food_requirements' in fish_data:
        food = fish_data['food_requirements']
        response_parts.append(f"खाने की आदत: {food['feeding_habit']}।")
        response_parts.append(f"आहार: {food['supplementary_feed']}।")
        response_parts.append(f"प्रोटीन की जरूरत: {food['protein_requirement']}।")
    
    # Growth cycle - simplified
    if 'growth_cycle' in fish_data:
        growth = fish_data['growth_cycle']
        # Try both possible key names for compatibility
        growth_time = growth.get('fingerling_to_market_size') or growth.get('fingerling_to_table_size')
        if growth_time:
            response_parts.append(f"बाजार आकार तक समय: {growth_time}।")
        if 'growth_rate' in growth:
            response_parts.append(f"वृद्धि दर: {growth['growth_rate']}।")
    
    # Polyculture - mention first 2-3 compatible fish
    if 'polyculture_compatible' in fish_data and len(fish_data['polyculture_compatible']) > 0:
        compatible = ", ".join(fish_data['polyculture_compatible'][:3])
        response_parts.append(f"साथ में पाल सकते हैं: {compatible}।")
    
    # Yield potential
    if 'yield_potential' in fish_data:
        yield_info = fish_data['yield_potential']
        if 'polyculture' in yield_info:
            response_parts.append(f"पॉलीकल्चर में उपज: {yield_info['polyculture']}।")
        elif 'monoculture' in yield_info:
            response_parts.append(f"उपज: {yield_info['monoculture']}।")
    
    # Market size
    if 'market_size' in fish_data:
        response_parts.append(f"बेचने का आकार: {fish_data['market_size']}।")
    
    # Important tips - mention first 3
    if 'yield_improvement_tips' in fish_data and len(fish_data['yield_improvement_tips']) > 0:
        tips = fish_data['yield_improvement_tips'][:3]
        response_parts.append(f"उपज बढ़ाने के उपाय: {'. '.join(tips)}।")
    
    # Special features
    if 'special_features' in fish_data:
        response_parts.append(f"विशेष गुण: {fish_data['special_features']}।")
    
    # Final tip
    if 'tips' in fish_data:
        response_parts.append(f"महत्वपूर्ण: {fish_data['tips']}")
    
    return " ".join(response_parts)

def handle_fish_database_query(text):
    """
    Handle pisciculture/fish database queries.
    Extract fish name and provide detailed information.
    Only responds when a fish keyword (machli/machhli/fish/मछली) is present.
    """
    # ── GATE CHECK: speak helpful redirect if no fish keyword present ─────
    text_lower = text.lower()
    if not any(kw in text_lower for kw in FISH_GATE_KEYWORDS):
        speak_hindi("क्या आप मछली पालन के बारे में पूछना चाहते हैं? तो कृपया 'मछली' शब्द के साथ पूछें। जैसे: रोहू मछली के बारे में बताओ।")
        return

    fish_name = extract_fish_name_from_query(text)

    if not fish_name:
        speak_hindi("माफ़ कीजिए, मुझे मछली का नाम समझ नहीं आया। कृपया फिर से पूछें।")
        return

    print(f"🐟 Fish database query for: '{fish_name}'")

    if fish_name not in fish_database:
        speak_hindi(f"माफ़ कीजिए, '{fish_name}' की जानकारी मेरे डेटाबेस में नहीं है।")
        print(f"❌ Fish '{fish_name}' not found in database")
        return

    fish_data = fish_database[fish_name]
    response = format_fish_information(fish_data, fish_name)

    # Split response into manageable chunks for speaking
    sentences = response.split("।")

    for i, sentence in enumerate(sentences):
        if sentence.strip():
            speak_hindi(sentence.strip() + "।")
            if i < len(sentences) - 1:
                time.sleep(0.3)

    print(f"✅ Provided information about: {fish_name}")


# ===================== TIMER GLOBALS =====================

# Multi-timer support: dictionary of timers
timers = {}
timer_counter = 0
timer_lock = threading.Lock()

# ===================== ALARM GLOBALS =====================

# Alarm support: list of scheduled alarms
alarms = []
alarm_counter = 0
alarm_lock = threading.Lock()
alarm_thread_running = False

# =================== LISTS GLOBALS ========================
LISTS_FILE = "lists.json"
user_lists = {}

# =================== CALENDAR GLOBALS =====================
CALENDAR_FILE = "calendar.json"
calendar_data = {}

# ==================== LIST FUNCTIONALITY ============================
def load_lists():
    global user_lists
    try:
        with open(LISTS_FILE, "r", encoding="utf-8") as f:
            user_lists = json.load(f)
        print("✅ Lists loaded")
    except:
        user_lists = {}

def save_lists():
    with open(LISTS_FILE, "w", encoding="utf-8") as f:
        json.dump(user_lists, f, ensure_ascii=False, indent=2)

def create_list(list_name):
    if list_name in user_lists:
        speak_hindi(f"{list_name} सूची पहले से मौजूद है।")
        return
    
    user_lists[list_name] = []
    save_lists()
    speak_hindi(f"{list_name} सूची बना दी गई है।")

def add_to_list(list_name, item):
    if list_name not in user_lists:
        speak_hindi(f"{list_name} नाम की कोई सूची नहीं है।")
        return
    
    user_lists[list_name].append(item)
    save_lists()
    speak_hindi(f"{item} को {list_name} सूची में जोड़ दिया गया।")

def read_list(list_name):
    if list_name not in user_lists:
        speak_hindi("यह सूची मौजूद नहीं है।")
        return
    
    items = user_lists[list_name]
    
    if not items:
        speak_hindi(f"{list_name} सूची खाली है।")
        return
    
    response = f"{list_name} सूची में निम्न चीजें हैं: "
    for i, item in enumerate(items, 1):
        response += f"{i}. {item}, "
    
    speak_hindi(response)

def remove_from_list(list_name, item):
    if list_name not in user_lists:
        speak_hindi("यह सूची मौजूद नहीं है।")
        return
    
    if item in user_lists[list_name]:
        user_lists[list_name].remove(item)
        save_lists()
        speak_hindi(f"{item} हटा दिया गया।")
    else:
        speak_hindi(f"{item} सूची में नहीं है।")

def extract_list_name(text):
    words = text.split()
    
    for i in range(len(words)):
        if words[i] == "सूची" and i > 0:
            return words[i-1]
    
    return "डिफ़ॉल्ट"

def extract_list_and_item_r(text):
    list_name = None
    item = None

    # Extract list name
    words = text.split()
    for i in range(len(words)):
        if "सूची" in words[i] and i > 0:
            list_name = words[i-1]
            break

    # Extract item (after "से")
    if "से" in words:
        idx = words.index("से")
        if idx + 1 < len(words):
            item = words[idx + 1]
        return list_name, item
    # Extract item (after "में")
    if "में" in words:
        idx = words.index("में")
        if idx + 1 < len(words):
            item = words[idx + 1]

    return list_name, item

def extract_list_and_item(text):
    list_name = None
    item = None

    # Extract list name
    words = text.split()
    for i in range(len(words)):
        if "सूची" in words[i] and i > 0:
            list_name = words[i-1]
            break

    # Extract item (after "में")
    if "में" in words:
        idx = words.index("में")
        if idx + 1 < len(words):
            item = words[idx + 1]

    return list_name, item

# ===================== CALENDAR FUNCTIONALITY =======================

def load_calendar():
    global calendar_data
    try:
        with open(CALENDAR_FILE, "r", encoding="utf-8") as f:
            calendar_data = json.load(f)
    except:
        calendar_data = {}

def save_calendar():
    with open(CALENDAR_FILE, "w", encoding="utf-8") as f:
        json.dump(calendar_data, f, ensure_ascii=False, indent=2)

def add_event(date_str, event_text):
    if date_str not in calendar_data:
        calendar_data[date_str] = []
    
    calendar_data[date_str].append(event_text)
    save_calendar()
    speak_hindi("इवेंट जोड़ दिया गया।")

def get_today_events():
    today = datetime.date.today().isoformat()
    
    if today not in calendar_data:
        speak_hindi("आज कोई इवेंट नहीं है।")
        return
    
    events = calendar_data[today]
    response = "आज के इवेंट हैं: "
    for e in events:
        response += e + ", "
    
    speak_hindi(response)

ACTION_PHRASES = [
    "जोड़ो", "जोड़ दो", "जोड़ दीजिए",
    "ऐड करो", "ऐड कर दो", "एड करो", "एड कर दो",
    "लिखो", "लिख दो",
    "दर्ज करो", "दर्ज कर दो",
    "शामिल करो", "शामिल कर दो",
    "नोट करो", "नोट कर दो",
    "चढ़ाओ", "चढ़ा दो",
    "डालो", "डाल दो", "जोड़ों", "जोर"
]

def clean_event_text(event_text):
    event_text = event_text.strip()

    # Remove action phrases
    for phrase in ACTION_PHRASES:
        if event_text.endswith(phrase):
            event_text = event_text[:-len(phrase)].strip()

    # Remove trailing generic helpers
    for word in ["करो", "दो", "दीजिए"]:
        if event_text.endswith(word):
            event_text = event_text[:-len(word)].strip()

    return event_text.strip()


def extract_date_and_event(text):
    words = text.split()
    day = None
    month = None
    event = None

    # 🔹 1. Check numeric day
    for w in words:
        if w.isdigit():
            day = int(w)
            break

    # 🔹 2. Check word-based day
    if not day:
        for w in words:
            if w in HINDI_NUMBERS:
                day = HINDI_NUMBERS[w]
                break

    if day and (day < 1 or day > 31):
        day = None

    # 🔹 3. Detect month
    for key, value in HINDI_MONTHS.items():
        if value in text:
            month = key
            break

    # 🔹 4. Build date
    if day and month:
        year = datetime.date.today().year
        date_obj = datetime.date(year, month, day)
        date_str = date_obj.isoformat()
    else:
        date_str = datetime.date.today().isoformat()

    # 🔹 5. Extract event after "को"
    if "को" in words:
        idx = words.index("को")
        raw_event = " ".join(words[idx+1:])
    else:
        raw_event = text

    event = clean_event_text(raw_event)

    return date_str, event
import datetime

def extract_date_from_text(text):
    today = datetime.date.today()

    # 🔹 Handle "आज"
    if "आज" in text:
        return today.isoformat()

    # 🔹 Handle "कल"
    if "कल" in text:
        return (today + datetime.timedelta(days=1)).isoformat()

    # 🔹 Handle "परसों"
    if "परसों" in text:
        return (today + datetime.timedelta(days=2)).isoformat()

    words = text.split()
    day = None
    month = None

    # 🔹 Check numeric day
    for w in words:
        if w.isdigit():
            day = int(w)
            break

    # 🔹 Check word-based day
    if not day:
        for w in words:
            if w in HINDI_NUMBERS:
                day = HINDI_NUMBERS[w]
                break

    # 🔹 Detect month
    for m in HINDI_MONTHS.values():
        if m in text:
            month = list(HINDI_MONTHS.keys())[list(HINDI_MONTHS.values()).index(m)]
            break

    if day and month:
        year = today.year
        try:
            date_obj = datetime.date(year, month, day)
            return date_obj.isoformat()
        except:
            return None

    return None

import json

def get_events_by_date(text):
    date_str = extract_date_from_text(text)

    if not date_str:
        speak_hindi("तारीख समझ में नहीं आई। कृपया फिर से बोलें।")
        return

    try:
        with open("calendar.json", "r", encoding="utf-8") as f:
            calendar_data = json.load(f)
    except:
        speak_hindi("कैलेंडर फ़ाइल नहीं मिल रही।")
        return

    if date_str in calendar_data:
        events = calendar_data[date_str]

        if len(events) == 0:
            speak_hindi("उस दिन कोई काम नहीं है।")
            return

        response = "उस दिन के काम हैं: "
        for i, event in enumerate(events, 1):
            response += f"{i}. {event}. "

        speak_hindi(response)

    else:
        speak_hindi("उस दिन कोई काम दर्ज नहीं है।")


# ===================== DICTIONARY FUNCTIONALITY =====================

# Load dictionary from file
DICTIONARY_FILE = "hindi_dictionary.json"
dictionary_data = {}

def load_dictionary():
    """Load Hindi dictionary from JSON file"""
    global dictionary_data
    try:
        with open(DICTIONARY_FILE, 'r', encoding='utf-8') as f:
            dictionary_data = json.load(f)
        print(f"✅ Loaded {len(dictionary_data)} words in dictionary from {DICTIONARY_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {DICTIONARY_FILE} not found. Dictionary functionality will not work.")
        dictionary_data = {}
    except json.JSONDecodeError:
        print(f"⚠️ Warning: {DICTIONARY_FILE} is not valid JSON. Dictionary functionality will not work.")
        dictionary_data = {}

def extract_word_from_query(text):
    """
    Extract the word user wants to know the meaning of.
    Handles patterns like:
    - "X का मतलब क्या है"
    - "X का अर्थ बताओ"
    - "X क्या होता है"
    - "X का meaning क्या है"
    """
    # Common patterns for asking word meaning
    patterns = [
        r"(.+?)\s*का\s*मतलब",
        r"(.+?)\s*का\s*अर्थ",
        r"(.+?)\s*क्या\s*होता\s*है",
        r"(.+?)\s*किसे\s*कहते\s*हैं",
        r"(.+?)\s*का\s*meaning",
        r"(.+?)\s*का\s*मीनिंग",
        r"meaning\s+of\s+(.+)",
        r"(.+?)\s*का\s*matlab"
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            word = match.group(1).strip()
            # Clean up the word
            word = word.replace("शब्द", "").strip()
            return word
    
    return None

def get_word_meaning(word):
    """
    Get the meaning of a word from the dictionary.
    Returns the meaning if found, None otherwise.
    """
    if not dictionary_data:
        return None
    
    # Try exact match first
    if word in dictionary_data:
        return dictionary_data[word]
    
    # Try case-insensitive match
    word_lower = word.lower()
    for dict_word, meaning in dictionary_data.items():
        if dict_word.lower() == word_lower:
            return meaning
    
    return None

def handle_dictionary_query(text):
    """
    Handle dictionary queries.
    Extract word and provide its meaning.
    """
    word = extract_word_from_query(text)
    
    if not word:
        speak_hindi("माफ़ कीजिए, मुझे शब्द समझ नहीं आया। कृपया फिर से पूछें।")
        return
    
    print(f"📖 Dictionary query for word: '{word}'")
    
    meaning = get_word_meaning(word)
    
    if meaning:
        response = f"{word} का अर्थ है: {meaning}"
        speak_hindi(response)
        print(f"✅ Found meaning: {meaning}")
    else:
        speak_hindi(f"माफ़ कीजिए, '{word}' शब्द मेरे शब्दकोश में नहीं है।")
        print(f"❌ Word '{word}' not found in dictionary")


# ===================== JOKE FUNCTIONALITY =====================

# Load jokes from file
JOKES_FILE = "hindi_jokes.txt"
jokes_list = []

def load_jokes():
    """Load all jokes from the text file"""
    global jokes_list
    try:
        with open(JOKES_FILE, 'r', encoding='utf-8') as f:
            jokes_list = [line.strip() for line in f if line.strip()]
        print(f"✅ Loaded {len(jokes_list)} jokes from {JOKES_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {JOKES_FILE} not found. Joke functionality will not work.")
        jokes_list = ["माफ़ कीजिए, मेरे पास अभी कोई जोक नहीं है।"]

def get_random_joke():
    """Get a random joke from the loaded jokes"""
    if not jokes_list:
        return "माफ़ कीजिए, मेरे पास अभी कोई जोक नहीं है।"
    return random.choice(jokes_list)

# ===================== FACT FUNCTIONALITY =====================

# Load facts from file
FACTS_FILE = "hindi_facts.txt"
facts_list = []

def load_facts():
    """Load all facts from the text file"""
    global facts_list
    try:
        with open(FACTS_FILE, 'r', encoding='utf-8') as f:
            facts_list = [line.strip() for line in f if line.strip()]
        print(f"✅ Loaded {len(facts_list)} facts from {FACTS_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {FACTS_FILE} not found. Fact functionality will not work.")
        facts_list = [
            "क्या आप जानते हैं कि मधुमक्खी का शहद कभी खराब नहीं होता?",
            "ऑक्टोपस के तीन दिल होते हैं।",
            "बाँस दुनिया का सबसे तेज़ बढ़ने वाला पौधा है।"
        ]

def get_random_fact():
    """Get a random fact from the loaded facts"""
    if not facts_list:
        return "माफ़ कीजिए, मेरे पास अभी कोई तथ्य नहीं है।"
    fact = random.choice(facts_list)
    return f"क्या आप जानते हैं? {fact}"

# ===================== RIDDLE FUNCTIONALITY =====================

# Load riddles from file
RIDDLES_FILE = "hindi_riddles.txt"
riddles_list = []
current_riddle = None
current_answer = None
awaiting_riddle_answer = False

def load_riddles():
    """Load all riddles from the text file"""
    global riddles_list
    try:
        with open(RIDDLES_FILE, 'r', encoding='utf-8') as f:
            riddles_list = [line.strip() for line in f if line.strip()]
        print(f"✅ Loaded {len(riddles_list)} riddles from {RIDDLES_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {RIDDLES_FILE} not found. Riddle functionality will not work.")
        riddles_list = ["माफ़ कीजिए, मेरे पास अभी कोई पहेली नहीं है।"]

def get_random_riddle():
    """
    Get a random riddle from the loaded riddles.
    Returns tuple: (question, answer)
    """
    global current_riddle, current_answer, awaiting_riddle_answer

    if not riddles_list:
        return "माफ़ कीजिए, मेरे पास अभी कोई पहेली नहीं है।", None
    
    riddle_line = random.choice(riddles_list)
    
    # Split riddle into question and answer
    # Format: "Question? उत्तर: Answer"
    if "उत्तर:" in riddle_line:
        parts = riddle_line.split("उत्तर:")
        question = parts[0].strip()
        answer = parts[1].strip() if len(parts) > 1 else ""
        return question, answer
    else:
        # If no answer format, return as is
        return riddle_line, None

def check_riddle_answer(user_answer, correct_answer):
    """
    Check if user's answer matches the correct answer.
    Uses fuzzy matching for flexibility.
    """
    if not correct_answer:
        return False
    
    # Normalize both answers
    user_ans = user_answer.lower().strip()
    correct_ans = correct_answer.lower().strip()
    
    # Exact match
    if user_ans == correct_ans:
        return True
    
    # Fuzzy match (80% similarity)
    similarity = fuzz.ratio(user_ans, correct_ans)
    if similarity >= 80:
        return True
    
    # Check if answer is contained in user response
    if correct_ans in user_ans or user_ans in correct_ans:
        return True
    
    return False


def handle_riddle_answer(user_text):
    """
    Process the user's spoken answer to the current riddle.
    Resets all riddle state regardless of outcome.
    Called BEFORE intent detection whenever awaiting_riddle_answer is True.
    Returns True so the caller knows this turn was consumed.
    """
    global awaiting_riddle_answer, current_riddle, current_answer

    print(f"🧩 CHECKING RIDDLE ANSWER...")
    print(f"   User said:       {user_text}")
    print(f"   Correct answer:  {current_answer}")

    # Normalise: strip answer-reveal prefix if user says "उत्तर है ..." or "जवाब है ..."
    cleaned = user_text
    for prefix in ["उत्तर है", "जवाब है", "उत्तर:", "जवाब:"]:
        if prefix in cleaned:
            cleaned = cleaned.split(prefix, 1)[-1].strip()

    speak_hindi(f"इस पहेली का उत्तर है {current_answer}।")
    print(f"   💡 Answer revealed: {current_answer}")

    # Always reset riddle state after the answer is processed
    awaiting_riddle_answer = False
    current_riddle = None
    current_answer = None
    return True

# ===================== FAQ FUNCTIONALITY =====================

# Load FAQs from file
FAQS_FILE = "hindi_faqs.txt"
faqs_list = []   # list of {"q": str, "keywords": [str], "a": str}

def load_faqs():
    """
    Load FAQs from hindi_faqs.txt.
    File format (one FAQ per line, pipe-separated):
        question keywords (comma-separated)|answer text
    Example:
        तुम कौन हो,राजू,assistant,पहचान|मैं राजू हूँ, आपका हिंदी वॉयस असिस्टेंट।
    Falls back to a hardcoded list if the file is missing, so the
    assistant still works without the file on first run.
    """
    global faqs_list

    HARDCODED_FAQS = [
        {
            "keywords": ["कौन", "तुम", "राजू", "कौन हो", "पहचान", "नाम", "identify", "naam"],
            "a": "मैं राजू हूँ, आपका ऑफलाइन हिंदी वॉयस असिस्टेंट। मैं Raspberry Pi पर चलता हूँ।"
        },
        {
            "keywords": ["क्या", "कर", "सकते", "काम", "feature", "function", "help", "sahayata", "madad"],
            "a": "मैं समय बता सकता हूँ, मौसम बता सकता हूँ, लाइट चालू-बंद कर सकता हूँ, टाइमर लगा सकता हूँ, जोक और पहेली सुना सकता हूँ।"
        },
        {
            "keywords": ["internet", "online", "cloud", "network", "server", "इंटरनेट", "ऑनलाइन", "डेटा", "data"],
            "a": "नहीं, मैं पूरी तरह ऑफलाइन काम करता हूँ। आपका कोई भी डेटा इंटरनेट पर नहीं जाता।"
        },
        {
            "keywords": ["safe", "सुरक्षित", "privacy", "गोपनीय", "gopaniyata", "secure", "private", "सुनता", "record", "store"],
            "a": "हाँ, मैं पूरी तरह सुरक्षित हूँ। मैं आपकी आवाज़ या डेटा कहीं नहीं भेजता। सब कुछ Raspberry Pi पर ही रहता है।"
        },
        {
            "keywords": ["बनाया", "बना", "build", "किसने", "developer", "बनाओ", "बनाया गया", "कैसे बना", "technology"],
            "a": "मुझे Python में बनाया गया है। Vosk से हिंदी आवाज़ पहचानता हूँ और eSpeak-NG से बोलता हूँ।"
        },
        {
            "keywords": ["हिंदी", "hindi", "language", "बोली", "भाषा", "समझते", "समझ"],
            "a": "हाँ, मैं हिंदी समझता और बोलता हूँ। मुझे ऑफलाइन हिंदी वॉयस असिस्टेंट के रूप में बनाया गया है।"
        },
        {
            "keywords": ["device", "hardware", "raspberry", "pi", "machine", "किस", "चलता", "system", "kis"],
            "a": "मैं Raspberry Pi पर चलता हूँ। यह ARM प्रोसेसर पर आधारित छोटा लेकिन शक्तिशाली कंप्यूटर है।"
        },
        {
            "keywords": ["model", "ai", "ml", "vosk", "wav2vec", "espeak", "neural", "machine learning", "मॉडल"],
            "a": "मैं Vosk मॉडल से हिंदी आवाज़ पहचानता हूँ और eSpeak-NG TTS से बोलता हूँ। सब कुछ CPU पर चलता है।"
        },
        {
            "keywords": ["कैसे", "हो", "हाल", "ठीक", "kaisa", "how are you", "कैसे हो", "कैसा"],
            "a": "मैं बिल्कुल ठीक हूँ! आपकी सेवा में तत्पर हूँ। बताइए, क्या मदद करूँ?"
        },
        {
            "keywords": ["wake", "जगाओ", "वेक", "word", "जगाने", "कैसे जगाएं", "शुरू", "activate"],
            "a": "मुझे जगाने के लिए 'राजू' बोलिए। फिर मैं आपकी बात सुनने के लिए तैयार हो जाऊँगा।"
        },
        {
            "keywords": ["battery", "बैटरी", "charge", "bijli", "बिजली", "power", "पावर", "current"],
            "a": "Raspberry Pi में बिल्ट-इन बैटरी नहीं होती। यह सीधे पावर अडैप्टर से चलता है।"
        },
        {
            "keywords": ["news", "khabar", "खबर", "समाचार", "samachar", "latest", "taaza", "ताज़ा"],
            "a": "माफ़ कीजिए, मैं पूरी तरह ऑफलाइन हूँ, इसलिए लाइव समाचार नहीं दे सकता।"
        },
    ]

    try:
        with open(FAQS_FILE, 'r', encoding='utf-8') as f:
            loaded = []
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '|' in line:
                    parts = line.split('|', 1)
                    kw_part = parts[0].strip()
                    answer  = parts[1].strip()
                    keywords = [k.strip() for k in kw_part.split(',') if k.strip()]
                    if keywords and answer:
                        loaded.append({"keywords": keywords, "a": answer})
            if loaded:
                faqs_list = loaded
                print(f"✅ Loaded {len(faqs_list)} FAQs from {FAQS_FILE}")
                return
    except FileNotFoundError:
        print(f"⚠️ {FAQS_FILE} not found. Using built-in FAQ list.")
    except Exception as e:
        print(f"⚠️ Error loading FAQs: {e}. Using built-in FAQ list.")

    faqs_list = HARDCODED_FAQS
    print(f"✅ Using {len(faqs_list)} built-in FAQs.")


def get_faq_answer(text):
    """
    Match user text against FAQ entries using substring search.

    Each keyword (single word OR multi-word phrase) is checked with
    'keyword in text' — this correctly handles both:
        single words : "राजधानी", "capital"
        phrases      : "सबसे बड़ा", "national anthem"

    Scoring: matched_keywords / total_keywords_in_entry
    The entry with the highest score (minimum 1 match) wins.

    Parameters
    ----------
    text : str   Normalised ASR transcript.

    Returns
    -------
    str | None
    """
    # Normalise: lower-case, collapse whitespace
    text_norm = re.sub(r'\s+', ' ', text.lower().strip())

    best_score  = 0.0
    best_answer = None

    for entry in faqs_list:
        keywords = entry["keywords"]
        if not keywords:
            continue

        # Substring check — works for both single words and phrases
        matches = sum(1 for kw in keywords if kw.lower() in text_norm)

        if matches == 0:
            continue

        score = matches / len(keywords)
        if score > best_score:
            best_score  = score
            best_answer = entry["a"]

    # Return best match (any entry with at least 1 keyword hit)
    return best_answer


def handle_faq(text):
    """
    Entry point called from the main loop when intent == "faq".
    Looks up the best FAQ answer and speaks it.
    Falls back to a polite Hindi message if nothing matches.

    Parameters
    ----------
    text : str   Raw normalised ASR transcript.
    """
    print(f"❓ FAQ INTENT TRIGGERED!")
    answer = get_faq_answer(text)

    if answer:
        print(f"   ✅ FAQ match found.")
        speak_hindi(answer)
    else:
        print(f"   ⚠️ No FAQ match. Using fallback.")
        speak_hindi("माफ़ कीजिए, मुझे इस सवाल का जवाब नहीं पता। कृपया अलग तरीके से पूछें।")

# ===================== DATE MAPPINGS =====================

# Hindi day names
HINDI_DAYS = {
    0: "सोमवार",
    1: "मंगलवार",
    2: "बुधवार",
    3: "गुरुवार",
    4: "शुक्रवार",
    5: "शनिवार",
    6: "रविवार"
}

# Hindi month names
HINDI_MONTHS = {
    1: "जनवरी",
    2: "फरवरी",
    3: "मार्च",
    4: "अप्रैल",
    5: "मई",
    6: "जून",
    7: "जुलाई",
    8: "अगस्त",
    9: "सितंबर",
    10: "अक्टूबर",
    11: "नवंबर",
    12: "दिसंबर"
}

# ===================== NUMBER AND OPERATION MAPPINGS =====================

# Hindi number words to digits
HINDI_NUMBERS = {
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
    "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14,
    "पंद्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19,
    "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23, "चौबीस": 24,
    "पच्चीस": 25, "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29,
    "तीस": 30, "इकतीस": 31, "बत्तीस": 32, "तैंतीस": 33, "चौंतीस": 34,
    "पैंतीस": 35, "छत्तीस": 36, "सैंतीस": 37, "अड़तीस": 38, "उनतालीस": 39,
    "चालीस": 40, "इकतालीस": 41, "बयालीस": 42, "तैंतालीस": 43, "चौवालीस": 44,
    "पैंतालीस": 45, "छियालीस": 46, "सैंतालीस": 47, "अड़तालीस": 48, "उनचास": 49,
    "पचास": 50, "इक्यावन": 51, "बावन": 52, "तिरपन": 53, "चौवन": 54,
    "पचपन": 55, "छप्पन": 56, "सत्तावन": 57, "अट्ठावन": 58, "उनसठ": 59,
    "साठ": 60, "इकसठ": 61, "बासठ": 62, "तिरसठ": 63, "चौंसठ": 64,
    "पैंसठ": 65, "छियासठ": 66, "सड़सठ": 67, "अड़सठ": 68, "उनहत्तर": 69,
    "सत्तर": 70, "इकहत्तर": 71, "बहत्तर": 72, "तिहत्तर": 73, "चौहत्तर": 74,
    "पचहत्तर": 75, "छिहत्तर": 76, "सतहत्तर": 77, "अठहत्तर": 78, "उन्यासी": 79,
    "अस्सी": 80, "इक्यासी": 81, "बयासी": 82, "तिरासी": 83, "चौरासी": 84,
    "पचासी": 85, "छियासी": 86, "सतासी": 87, "अट्ठासी": 88, "नवासी": 89,
    "नब्बे": 90, "इक्यानवे": 91, "बानवे": 92, "तिरानवे": 93, "चौरानवे": 94,
    "पचानवे": 95, "छियानवे": 96, "सत्तानवे": 97, "अट्ठानवे": 98, "निन्यानवे": 99,
    "सौ": 100, "हजार": 1000
}

# Operations mapping
OPERATIONS = {
    "plus": "+", "प्लस": "+", "जोड़": "+", "जोड़ो": "+", "और": "+",
    "minus": "-", "माइनस": "-", "घटा": "-", "घटाओ": "-", "घटाना": "-",
    "multiply": "*", "गुणा": "*", "गुना": "*", "ईंटो": "*", "इन": "*", "इंटू": "*","मल्टीप्लय": "*","मल्टीप्लाई": "*",
    "divide": "/", "भाग": "/", "डिवाइड": "/", "बाटा": "/",
    "percent": "%", "प्रतिशत": "%", "परसेंट": "%",
    "square": "**2", "वर्ग": "**2", "स्क्वायर": "**2", "स्क्वेयर": "**2",
    "cube": "**3", "घन": "**3","क्यूब": "**3"
}

# Numbers to Hindi words for response
NUMBER_TO_HINDI = {
    0: "शून्य", 1: "एक", 2: "दो", 3: "तीन", 4: "चार",
    5: "पांच", 6: "छह", 7: "सात", 8: "आठ", 9: "नौ",
    10: "दस", 11: "ग्यारह", 12: "बारह", 13: "तेरह", 14: "चौदह",
    15: "पंद्रह", 16: "सोलह", 17: "सत्रह", 18: "अठारह", 19: "उन्नीस",
    20: "बीस", 21: "इक्कीस", 22: "बाईस", 23: "तेईस", 24: "चौबीस",
    25: "पच्चीस", 26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस", 29: "उनतीस",
    30: "तीस", 40: "चालीस", 50: "पचास", 60: "साठ", 70: "सत्तर",
    80: "अस्सी", 90: "नब्बे", 100: "सौ"
}

# ===================== UNIT CONVERSION MAPPINGS =====================

# Conversion trigger words
CONVERSION_TRIGGERS = ["में", "convert", "कन्वर्ट", "बदलो"]

# Length units - All conversions to meters (base unit)
LENGTH_UNITS = {
    # Metric
    "मीटर": 1.0, "meter": 1.0, "metre": 1.0,
    "किलोमीटर": 1000.0, "kilometer": 1000.0, "km": 1000.0,
    "सेंटीमीटर": 0.01, "centimeter": 0.01, "cm": 0.01,
    "मिलीमीटर": 0.001, "millimeter": 0.001, "mm": 0.001,
    # Imperial
    "इंच": 0.0254, "inch": 0.0254,
    "फुट": 0.3048, "foot": 0.3048, "feet": 0.3048,
    "गज": 0.9144, "yard": 0.9144,
    "मील": 1609.34, "mile": 1609.34
}

# Weight units - All conversions to kilograms (base unit)
WEIGHT_UNITS = {
    # Metric
    "किलोग्राम": 1.0, "kilogram": 1.0, "kg": 1.0, "किलो": 1.0,"कीलो": 1.0,"कीलोग्राम": 1.0,
    "ग्राम": 0.001, "gram": 0.001, "gm": 0.001,
    "मिलीग्राम": 0.000001, "milligram": 0.000001, "mg": 0.000001,
    "टन": 1000.0, "ton": 1000.0, "tonne": 1000.0,"तन": 1000.0,
    # Imperial
    "पाउंड": 0.453592, "pound": 0.453592, "lb": 0.453592,
    "औंस": 0.0283495, "ounce": 0.0283495, "oz": 0.0283495
}

# Time units - All conversions to seconds (base unit)
TIME_UNITS = {
    "सेकंड": 1.0, "second": 1.0, "sec": 1.0,"सैकंड": 1.0,"सेकेंड": 1.0,
    "मिनट": 60.0, "minute": 60.0, "min": 60.0,
    "घंटा": 3600.0, "hour": 3600.0, "घंटे": 3600.0,
    "दिन": 86400.0, "day": 86400.0,
    "सप्ताह": 604800.0, "week": 604800.0, "हफ्ता": 604800.0,
    "महीना": 2592000.0, "month": 2592000.0,
    "साल": 31536000.0, "year": 31536000.0, "वर्ष": 31536000.0
}

# Unit display names for output
UNIT_DISPLAY_NAMES = {
    # Length
    "मीटर": "मीटर", "meter": "मीटर", "metre": "मीटर",
    "किलोमीटर": "किलोमीटर", "kilometer": "किलोमीटर", "km": "किलोमीटर",
    "सेंटीमीटर": "सेंटीमीटर", "centimeter": "सेंटीमीटर", "cm": "सेंटीमीटर",
    "मिलीमीटर": "मिलीमीटर", "millimeter": "मिलीमीटर", "mm": "मिलीमीटर",
    "इंच": "इंच", "inch": "इंच",
    "फुट": "फुट", "foot": "फुट", "feet": "फुट",
    "गज": "गज", "yard": "गज",
    "मील": "मील", "mile": "मील",
    # Weight
    "किलोग्राम": "किलोग्राम", "kilogram": "किलोग्राम", "kg": "किलोग्राम", "किलो": "किलोग्राम",
    "ग्राम": "ग्राम", "gram": "ग्राम", "gm": "ग्राम",
    "मिलीग्राम": "मिलीग्राम", "milligram": "मिलीग्राम", "mg": "मिलीग्राम",
    "टन": "टन", "ton": "टन", "tonne": "टन",
    "पाउंड": "पाउंड", "pound": "पाउंड", "lb": "पाउंड",
    "औंस": "औंस", "ounce": "औंस", "oz": "औंस",
    # Time
    "सेकंड": "सेकंड", "second": "सेकंड", "sec": "सेकंड",
    "मिनट": "मिनट", "minute": "मिनट", "min": "मिनट",
    "घंटा": "घंटा", "hour": "घंटा", "घंटे": "घंटा",
    "दिन": "दिन", "day": "दिन",
    "सप्ताह": "सप्ताह", "week": "सप्ताह", "हफ्ता": "सप्ताह",
    "महीना": "महीना", "month": "महीना",
    "साल": "साल", "year": "साल", "वर्ष": "साल"
}


# ===================== ALARM FUNCTIONS =====================

def extract_alarm_time(text):
    """
    Extract alarm time from Hindi / Hinglish / mixed speech.

    Handles ALL of these forms:
      • Pure digits          : "10 10 ka alarm"       → 10:10
      • Digit + baj kar      : "10 baj kar 30 minute" → 10:30
      • Word + baj kar       : "das baj kar das minute"→ 10:10
      • Devanagari + baj kar : "दस बज कर दस मिनट"    → 10:10
      • Context prefixes     : raat/subah/shaam/dopahar/am/pm
      • 24-hour bare digits  : "22 baje ka alarm"     → 22:00

    Returns: (hour, minute) or (None, None)
    """
    import re

    print(f"\n{'='*70}")
    print(f"🔍 ALARM TIME PARSING")
    print(f"   Input: {text}")
    print(f"{'='*70}")

    # ── 0. Normalise ──────────────────────────────────────────────────────
    # Work on a lowercase copy for ASCII/Hinglish parts;
    # keep original for Devanagari comparisons.
    t = text.strip()
    tl = t.lower()

    # Normalise common AM/PM spellings
    tl = tl.replace("एएम", " am ").replace("पीएम", " pm ")
    tl = tl.replace("ए एम", " am ").replace("पी एम", " pm ")
    tl = re.sub(r'\s+', ' ', tl).strip()

    # ── 1. Context detection ──────────────────────────────────────────────
    has_am     = bool(re.search(r'\bam\b', tl))
    has_pm     = bool(re.search(r'\bpm\b', tl))
    has_subah  = "सुबह" in t or bool(re.search(r'\bsubah\b', tl))
    has_shaam  = "शाम"  in t or bool(re.search(r'\bshaam\b', tl))
    has_raat   = "रात"  in t or bool(re.search(r'\braat\b',  tl))
    has_dopahar= "दोपहर" in t or bool(re.search(r'\bdopahar\b', tl))

    print(f"   Context: am={has_am} pm={has_pm} subah={has_subah} "
          f"shaam={has_shaam} raat={has_raat} dopahar={has_dopahar}")

    # ── 2. Number-word lookup tables ──────────────────────────────────────
    # Maps every spoken/written form → integer value.
    # Used for BOTH hour and minute extraction.
    NUM_WORDS = {
        # Devanagari 0-59
        'शून्य': 0, 'एक': 1, 'दो': 2, 'तीन': 3, 'चार': 4,
        'पांच': 5, 'पाँच': 5, 'पाच': 5,
        'छह': 6, 'छः': 6, 'सात': 7, 'आठ': 8, 'नौ': 9,
        'दस': 10, 'ग्यारह': 11, 'बारह': 12,
        'तेरह': 13, 'चौदह': 14, 'पंद्रह': 15, 'सोलह': 16,
        'सत्रह': 17, 'अठारह': 18, 'उन्नीस': 19, 'बीस': 20,
        'इक्कीस': 21, 'बाईस': 22, 'तेईस': 23,
        'चौबीस': 24, 'पच्चीस': 25, 'पचीस': 25,
        'छब्बीस': 26, 'सत्ताईस': 27, 'अट्ठाईस': 28,
        'उनतीस': 29, 'तीस': 30,
        'इकतीस': 31, 'बत्तीस': 32, 'तैंतीस': 33, 'चौंतीस': 34,
        'पैंतीस': 35, 'छत्तीस': 36, 'सैंतीस': 37,
        'अड़तीस': 38, 'उनतालीस': 39, 'चालीस': 40,
        'इकतालीस': 41, 'बयालीस': 42, 'तैंतालीस': 43,
        'चौवालीस': 44, 'पैंतालीस': 45, 'छियालीस': 46,
        'सैंतालीस': 47, 'अड़तालीस': 48, 'उनचास': 49, 'पचास': 50,
        'इक्यावन': 51, 'बावन': 52, 'तिरपन': 53, 'चौवन': 54,
        'पचपन': 55, 'छप्पन': 56, 'सत्तावन': 57,
        'अट्ठावन': 58, 'उनसठ': 59,
        # Hinglish (romanized) 0-59
        'zero': 0, 'shunya': 0,
        'ek': 1, 'do': 2, 'teen': 3, 'char': 4,
        'paanch': 5, 'paach': 5, 'chhe': 6, 'chha': 6, 'chhah': 6,
        'saat': 7, 'sat': 7, 'aath': 8, 'ath': 8, 'nau': 9, 'naw': 9,
        'das': 10, 'gyarah': 11, 'gyara': 11, 'barah': 12, 'bara': 12,
        'terah': 13, 'tera': 13, 'chaudah': 14, 'chaudan': 14,
        'pandrah': 15, 'pandara': 15, 'solah': 16, 'sola': 16,
        'satrah': 17, 'satra': 17, 'atharah': 18, 'athara': 18,
        'unnees': 19, 'unnis': 19, 'bees': 20, 'bis': 20,
        'ikkis': 21, 'bais': 22, 'teis': 23,
        'chaubees': 24, 'pachees': 25, 'chhabbees': 26,
        'sattaees': 27, 'atthaees': 28, 'untees': 29, 'tees': 30,
        'iktees': 31, 'battees': 32, 'taintees': 33, 'chountees': 34,
        'paintees': 35, 'chhattees': 36, 'saintees': 37,
        'adtees': 38, 'untalees': 39, 'chaalees': 40,
        'iktalees': 41, 'bayalees': 42, 'taintalees': 43,
        'chauwalees': 44, 'paintaalees': 45, 'chhiyalees': 46,
        'saintalees': 47, 'adtalees': 48, 'unchaas': 49, 'pachaas': 50,
        'ikyavan': 51, 'bawan': 52, 'tirpan': 53, 'chauwan': 54,
        'pachpan': 55, 'chhappan': 56, 'sattavan': 57,
        'atthavan': 58, 'unsath': 59,
    }

    def word_to_num(w):
        """Return integer for a word (Devanagari or Hinglish), or None."""
        return NUM_WORDS.get(w) if w else None

    def extract_num_token(token):
        """
        Given a single token (word or digit-string), return its integer value
        or None.
        """
        token = token.strip()
        if re.fullmatch(r'\d+', token):
            return int(token)
        return word_to_num(token.lower()) or word_to_num(token)

    # ── 3. Tokenise the input ─────────────────────────────────────────────
    # Split on whitespace; keep Devanagari and ASCII tokens together
    tokens = re.split(r'\s+', tl)           # lowercase tokens (Hinglish/digits)
    tokens_orig = re.split(r'\s+', t)        # original-case tokens (Devanagari)

    # ── 4. "baj kar / baj ke / bajkar / bajke" separator strategy ─────────
    #
    # Pattern: <hour_token> <baj…> <minute_token> <minute_keyword>
    # "baj kar", "baj ke", "bajkar", "bajke", "baj ke", "bajke"
    # Devanagari: "बज कर", "बज के", "बजकर", "बजके", "बज"
    #
    # We look for this separator in the LOWERCASE token stream and then
    # pick the number BEFORE it as hour and the number AFTER it as minute.

    # Build a single string from lowercase tokens for pattern matching
    tl_spaced = ' ' + tl + ' '   # pad to simplify boundary checks

    # "baj" variants (after which comes kar/ke optionally)
    BAJ_PATTERN = re.compile(
        r'(?:बज\s*(?:कर|के|का)?|bajkar|bajke|baj\s*kar|baj\s*ke|baj\s*ka|baje\s*ka|baj(?=\s))'
    )

    hour = None
    minute = 0
    strategy = None

    baj_match = BAJ_PATTERN.search(tl_spaced) or BAJ_PATTERN.search(' ' + t + ' ')
    if baj_match:
        # ── Strategy A: "baj kar" separator ──────────────────────────────
        # text before baj → find the last number (= hour)
        # text after  baj → find the first number before "minute" keyword (= minute)
        pre  = tl_spaced[:baj_match.start()].strip()
        post = tl_spaced[baj_match.end():].strip()

        print(f"   [BAJ-KAR] pre='{pre}'  post='{post}'")

        # Extract hour from pre-part: try last digit token, else last word token
        pre_tokens = pre.split()

        # Special case: pre-part has 2 digit tokens → "HH MM baj…" (hour and minute both before baj)
        pre_digits = re.findall(r'\d+', pre)
        if len(pre_digits) >= 2:
            ph, pm_pre = int(pre_digits[0]), int(pre_digits[1])
            if 0 <= ph <= 23 and 0 <= pm_pre <= 59:
                hour   = ph
                minute = pm_pre
                print(f"   [BAJ-KAR] two-digit pre → hour={hour}, minute={minute}")
        
        if hour is None:
            for tok in reversed(pre_tokens):
                v = extract_num_token(tok)
                # also check corresponding Devanagari token if positions align
                if v is None:
                    # try original text token at same position
                    orig_pre = (' ' + t + ' ')[:baj_match.start()].strip().split()
                    for ot in reversed(orig_pre):
                        v = extract_num_token(ot)
                        if v is not None:
                            break
                if v is not None and 0 <= v <= 23:
                    hour = v
                    print(f"   [BAJ-KAR] hour from '{tok}': {hour}")
                    break

        # Extract minute from post-part (only if not already set from two-digit pre)
        if minute == 0:
            # minute keywords (lower)
            MIN_KW = r'(?:minute|minutes|min|मिनट|मिनिट|minat|minit)'
            # find number immediately before minute keyword
            min_match = re.search(
                r'(\d+|' + '|'.join(re.escape(k) for k in NUM_WORDS) + r')\s*' + MIN_KW,
                post
            )
            if not min_match:
                # also search in original-case post
                post_orig = (' ' + t + ' ')[baj_match.end():].strip()
                min_match = re.search(
                    r'(\d+|' + '|'.join(re.escape(k) for k in NUM_WORDS) + r')\s*' + MIN_KW,
                    post_orig
                )
            if min_match:
                raw = min_match.group(1)
                v = extract_num_token(raw)
                if v is not None and 0 <= v <= 59:
                    minute = v
                    print(f"   [BAJ-KAR] minute from '{raw}': {minute}")
            else:
                # No "minute" keyword — check if post begins with a number (bare: "10 ka alarm")
                post_toks = post.split()
                if post_toks:
                    v = extract_num_token(post_toks[0])
                    if v is not None and 0 <= v <= 59:
                        minute = v
                        print(f"   [BAJ-KAR] bare minute from post[0] '{post_toks[0]}': {minute}")

        strategy = "baj-kar"

    if hour is None:
        # ── Strategy B: digit scan ────────────────────────────────────────
        # Collect all digit sequences from the lowercase text
        digit_tokens = re.findall(r'\d+', tl)
        print(f"   [DIGIT] tokens: {digit_tokens}")

        if len(digit_tokens) == 1:
            hour   = int(digit_tokens[0])
            minute = 0
            strategy = "digit-single"
            print(f"   [DIGIT] single → hour={hour}")

        elif len(digit_tokens) >= 2:
            n1, n2 = int(digit_tokens[0]), int(digit_tokens[1])
            # "minute" keyword present → n1=hour, n2=minute (explicit)
            has_min_kw = bool(re.search(r'(?:minute|minutes|min|मिनट|मिनिट)', tl + ' ' + t))
            if has_min_kw:
                if 0 <= n1 <= 23 and 0 <= n2 <= 59:
                    hour, minute = n1, n2
                    strategy = "digit-pair-minute-kw"
                    print(f"   [DIGIT+MIN_KW] hour={hour}, minute={minute}")
            else:
                # No minute keyword — both numbers bare: "10 10 ka alarm"
                if 0 <= n1 <= 23 and 0 <= n2 <= 59:
                    hour, minute = n1, n2
                    strategy = "digit-pair-bare"
                    print(f"   [DIGIT-BARE] hour={hour}, minute={minute}")
                elif 0 <= n1 <= 23:
                    hour, minute = n1, 0
                    strategy = "digit-hour-only"
                    print(f"   [DIGIT] hour={hour}, minute=0 (n2={n2} out of range)")
                elif 0 <= n2 <= 23:
                    hour, minute = n2, 0
                    strategy = "digit-2nd"
                    print(f"   [DIGIT] hour from n2={hour}")

    if hour is None:
        # ── Strategy C: pure word scan ────────────────────────────────────
        # No digits at all. Scan token-by-token for number words.
        # Use "baj" as separator if present, else pick first valid hour word,
        # then look for minute word near "minute" keyword.
        print(f"   [WORD] scanning tokens: {tokens}")

        MIN_KW_SET = {'minute','minutes','min','मिनट','मिनिट','minat','minit'}

        # Find first token that is a valid hour
        for i, tok in enumerate(tokens):
            v = extract_num_token(tok)
            if v is None:
                v = extract_num_token(tokens_orig[i] if i < len(tokens_orig) else tok)
            if v is not None and 0 <= v <= 23:
                hour = v
                print(f"   [WORD] hour from token[{i}]='{tok}': {hour}")
                # Now look for minute: find "minute" keyword and take token before it
                for j in range(i + 1, len(tokens)):
                    if tokens[j] in MIN_KW_SET:
                        # token before minute keyword
                        if j > 0:
                            raw = tokens[j - 1]
                            vm = extract_num_token(raw)
                            if vm is None and j - 1 < len(tokens_orig):
                                vm = extract_num_token(tokens_orig[j - 1])
                            if vm is not None and 0 <= vm <= 59:
                                minute = vm
                                print(f"   [WORD] minute from token[{j-1}]='{raw}': {minute}")
                        break
                break
        strategy = "word-scan"

    if hour is None:
        print(f"   ✗ Could not extract hour")
        print(f"{'='*70}\n")
        return None, None

    print(f"   Strategy: {strategy} | Raw: {hour}:{minute:02d}")

    # ── 5. Apply time-of-day context (convert to 24-h) ───────────────────
    if has_am:
        if hour == 12:
            hour = 0          # 12 AM = midnight
        print(f"   ✓ AM → {hour:02d}:{minute:02d}")

    elif has_pm:
        if hour != 12 and hour < 12:
            hour += 12        # 1–11 PM → 13–23
        print(f"   ✓ PM → {hour:02d}:{minute:02d}")

    elif has_subah:
        if hour == 12:
            hour = 0          # subah 12 = midnight edge
        print(f"   ✓ Subah → {hour:02d}:{minute:02d}")

    elif has_dopahar:
        if 1 <= hour < 12:
            hour += 12        # dopahar 1–11 → 13–23
        print(f"   ✓ Dopahar → {hour:02d}:{minute:02d}")

    elif has_shaam:
        if hour < 12:
            hour += 12        # shaam always PM
        print(f"   ✓ Shaam → {hour:02d}:{minute:02d}")

    elif has_raat:
        # raat 1–5   → early morning AM (keep as-is)
        # raat 6–11  → evening / night  (add 12)
        # raat 12    → midnight (keep as 0 or 12 both fine; treat as 0)
        if 6 <= hour <= 11:
            hour += 12
        elif hour == 12:
            hour = 0
        print(f"   ✓ Raat → {hour:02d}:{minute:02d}")

    else:
        # No context word
        if hour >= 13:
            print(f"   ✓ 24-h format assumed")
        else:
            print(f"   ⚠️ No context — ambiguous, keeping as-is (AM assumed)")

    # ── 6. Final validation ───────────────────────────────────────────────
    if not (0 <= hour <= 23) or not (0 <= minute <= 59):
        print(f"   ✗ Invalid time after conversion: {hour}:{minute}")
        print(f"{'='*70}\n")
        return None, None

    print(f"🎯 FINAL: {hour:02d}:{minute:02d}")
    print(f"{'='*70}\n")
    return hour, minute

def schedule_alarm(hour, minute):
    """
    Schedule an alarm for the specified time.
    Returns alarm ID if successful, None otherwise.
    """
    global alarm_counter, alarms, alarm_thread_running
    
    with alarm_lock:
        alarm_counter += 1
        alarm_id = alarm_counter
        
        # Calculate target time
        now = datetime.datetime.now()
        target_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        
        # If target time is in the past, schedule for tomorrow
        if target_time <= now:
            target_time += datetime.timedelta(days=1)
            print(f"⏰ Alarm time has passed today, scheduling for tomorrow")
        
        alarm_info = {
            'id': alarm_id,
            'hour': hour,
            'minute': minute,
            'target_time': target_time,
            'active': True
        }
        
        alarms.append(alarm_info)
        print(f"⏰ Alarm {alarm_id} scheduled for {target_time.strftime('%Y-%m-%d %H:%M')}")
    
    # Start alarm monitoring thread if not already running
    if not alarm_thread_running:
        alarm_monitor_thread = threading.Thread(target=monitor_alarms, daemon=True)
        alarm_monitor_thread.start()
    
    return alarm_id

def monitor_alarms():
    """
    Background thread that monitors all active alarms.
    Triggers alarm when time is reached.
    """
    global alarm_thread_running
    alarm_thread_running = True
    
    print("🔔 Alarm monitor thread started")
    
    while True:
        time.sleep(10)  # Check every 10 seconds
        
        now = datetime.datetime.now()
        triggered_alarms = []
        
        with alarm_lock:
            for alarm in alarms:
                if alarm['active'] and now >= alarm['target_time']:
                    triggered_alarms.append(alarm)
        
        # Trigger alarms outside the lock to avoid blocking
        for alarm in triggered_alarms:
            print(f"🔔 ALARM {alarm['id']} TRIGGERED at {now.strftime('%H:%M')}")
            trigger_alarm(alarm)
        
        # Check if any alarms are still active
        with alarm_lock:
            active_count = sum(1 for a in alarms if a['active'])
            if active_count == 0:
                alarm_thread_running = False
                print("🔔 No more active alarms, monitor thread exiting")
                break

def trigger_alarm(alarm_info):
    """
    Trigger the alarm - announce time repeatedly for 30 seconds.
    """
    alarm_id = alarm_info['id']
    hour     = alarm_info['hour']
    minute   = alarm_info['minute']
    
    # Mark alarm as inactive
    with alarm_lock:
        alarm_info['active'] = False
    
    # Announce alarm
    speak_hindi(f"अलार्म नंबर {alarm_id}! समय हो गया है!")
    
    # Loop the time announcement for 30 seconds
    print(f"🔊 Looping alarm announcement for 30 seconds...")
    play_alarm_sound(30, hour, minute)
    
    print(f"✅ Alarm {alarm_id} completed")

def play_alarm_sound(duration_seconds, hour, minute):
    """
    Loop the alarm announcement using espeak-ng via speak_hindi.
    Keeps repeating "<HH:MM> ka alarm ho gaya" until duration_seconds elapses.
    """
    # Build the Hindi time announcement string
    if minute == 0:
        time_str = f"{hour} baje"
    else:
        time_str = f"{hour} baj kar {minute} minute"

    announcement = f"{time_str} ka alarm ho gaya"

    print(f"🔔 Looping: '{announcement}' for {duration_seconds}s")

    end_time = time.time() + duration_seconds
    while time.time() < end_time:
        speak_hindi(announcement)

def get_all_alarms_status():
    """
    Get status of all active alarms.
    Returns list of alarm info dictionaries.
    """
    with alarm_lock:
        active_alarms = [a for a in alarms if a['active']]
        
        result = []
        now = datetime.datetime.now()
        
        for alarm in active_alarms:
            time_diff = alarm['target_time'] - now
            hours_left = int(time_diff.total_seconds() // 3600)
            minutes_left = int((time_diff.total_seconds() % 3600) // 60)
            
            result.append({
                'id': alarm['id'],
                'hour': alarm['hour'],
                'minute': alarm['minute'],
                'hours_left': hours_left,
                'minutes_left': minutes_left,
                'target_time': alarm['target_time']
            })
        
        return result

def cancel_alarm(alarm_id=None):
    """
    Cancel an alarm by ID, or all alarms if ID is None.
    Returns (success, count) tuple.
    """
    with alarm_lock:
        if alarm_id is None:
            # Cancel all alarms
            count = sum(1 for a in alarms if a['active'])
            for alarm in alarms:
                alarm['active'] = False
            print(f"🔕 Cancelled all {count} alarms")
            return (count > 0, count)
        else:
            # Cancel specific alarm
            for alarm in alarms:
                if alarm['id'] == alarm_id and alarm['active']:
                    alarm['active'] = False
                    print(f"🔕 Cancelled alarm {alarm_id}")
                    return (True, 1)
            
            print(f"❌ Alarm {alarm_id} not found or already inactive")
            return (False, 0)

def extract_alarm_number(text):
    """
    Extract alarm number for cancellation with BETTER pattern matching.
    Returns: (alarm_id, cancel_all)
    
    Priority order:
    1. Specific alarm number found  → cancel that alarm
    2. Explicit "all" keyword found → cancel all
    3. No number, no "all" keyword  → cancel all (default)
    """
    import re
    
    text_lower = text.lower()
    
    print(f"\n{'='*70}")
    print(f"🔍 ALARM CANCELLATION PARSING")
    print(f"   Input: '{text}'")
    print(f"{'='*70}")
    
    # ── PRIORITY 1: Look for specific alarm number FIRST ──────────────────
    
    # 1a. Digit patterns — e.g. "अलार्म 2", "alarm number 1", "अलार्म नंबर 3"
    digit_patterns = [
        r'(?:अलार्म|alarm)\s*(?:नंबर|number|नम्बर|नं\.?)?\s*(\d+)',
        r'(?:नंबर|number|नम्बर|नं\.?)\s*(\d+)\s*(?:अलार्म|alarm)',
        r'(?:नंबर|number|नम्बर|नं\.?)\s*(\d+)',
        r'(\d+)\s*(?:अलार्म|alarm)',
    ]
    
    for i, pattern in enumerate(digit_patterns):
        match = re.search(pattern, text_lower)
        if match:
            alarm_id = int(match.group(1))
            print(f"   ✓ Digit pattern {i+1} matched → alarm #{alarm_id}")
            print(f"{'='*70}\n")
            return alarm_id, False
    
    # 1b. English spoken-digit words — e.g. "alarm one", "अलार्म वन"
    english_num_map = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फाइव": 5,
    }
    for word, num in english_num_map.items():
        # Use word-boundary-safe check: word must appear near alarm context
        if word in text_lower or word in text:
            # Make sure there's an alarm keyword nearby (within the sentence)
            has_alarm_kw = ('alarm' in text_lower or 'अलार्म' in text)
            if has_alarm_kw:
                print(f"   ✓ English/Romanised word '{word}' → alarm #{num}")
                print(f"{'='*70}\n")
                return num, False
    
    # 1c. Hindi number words for alarm ID — e.g. "अलार्म दो बंद करो"
    hindi_alarm_nums = {
        'एक': 1, 'दो': 2, 'तीन': 3, 'चार': 4, 'पांच': 5,
        'पाँच': 5, 'छह': 6, 'सात': 7, 'आठ': 8, 'नौ': 9, 'दस': 10,
    }
    # Only match Hindi word as alarm ID if "अलार्म" or "alarm" appears in text
    has_alarm_kw = ('alarm' in text_lower or 'अलार्म' in text)
    if has_alarm_kw:
        all_phrases = ['सभी', 'सब अलार्म', 'सारे अलार्म']
        is_all_phrase = any(ap in text for ap in all_phrases)
        if not is_all_phrase:
            # Sort by length descending to avoid shorter words shadowing longer ones
            for word, num in sorted(hindi_alarm_nums.items(), key=lambda x: -len(x[0])):
                # Pattern: alarm/alarm-number keyword, then optionally whitespace,
                # then the number word — must be DIRECTLY after alarm keyword (≤6 chars gap)
                vicinity = r'(?:अलार्म|alarm|नंबर|number).{0,6}' + re.escape(word) + r'(?!\S)'
                if re.search(vicinity, text):
                    print(f"   ✓ Hindi number word '{word}' → alarm #{num}")
                    print(f"{'='*70}\n")
                    return num, False
    
    # ── PRIORITY 2: Check for explicit "all alarms" keywords ──────────────
    # These must be clearly "all" indicators combined with an alarm keyword
    all_alarm_phrases = [
        'सभी अलार्म', 'सब अलार्म', 'सारे अलार्म', 'सभी alarm', 'सब alarm',
        'sabhi alarm', 'sab alarm', 'saare alarm', 'all alarm',
        'सारे alarm', 'सभी alarms', 'all alarms',
    ]
    
    for phrase in all_alarm_phrases:
        if phrase in text or phrase in text_lower:
            print(f"   ✓ Found 'ALL ALARMS' phrase: '{phrase}' → Cancel ALL")
            print(f"{'='*70}\n")
            return None, True
    
    # Standalone "all" words that clearly mean cancel-all even without alarm word
    standalone_all = ['sabhi', 'saare', 'सारे', 'सभी']
    for word in standalone_all:
        if word in text or word in text_lower:
            print(f"   ✓ Found standalone 'all' keyword: '{word}' → Cancel ALL")
            print(f"{'='*70}\n")
            return None, True
    
    # ── PRIORITY 3: Default — no number, no "all" → cancel all ────────────
    print(f"   ⚠️ No specific alarm number found → Cancel ALL (default)")
    print(f"{'='*70}\n")
    return None, True

# ===================== ENHANCED TIMER FUNCTIONS =====================

def test_timer_cancellation(test_text):
    """Test function to debug timer cancellation parsing"""
    print("\n" + "="*60)
    print(f"TESTING: '{test_text}'")
    timer_id, cancel_all = extract_timer_number(test_text)
    print(f"RESULT: timer_id={timer_id}, cancel_all={cancel_all}")
    print("="*60 + "\n")

def hindi_number_to_int(word):
    """Convert Hindi number words to integers (1-100+)"""
    hindi_nums = {
        # 1-10
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, 
        "पांच": 5, "पाँच": 5, "पाच": 5,
        "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
        # 11-20
        "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15,
        "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20,
        # 21-30
        "इक्कीस": 21, "बाईस": 22, "तेईस": 23, "चौबीस": 24, "पच्चीस": 25,
        "पचीस": 25, "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30,
        # Multiples of 10
        "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100,
        # 31-39
        "इकतीस": 31, "बत्तीस": 32, "तैंतीस": 33, "चौंतीस": 34, "पैंतीस": 35,
        "छत्तीस": 36, "सैंतीस": 37, "अड़तीस": 38, "उनतालीस": 39,
        # 41-49
        "इकतालीस": 41, "बयालीस": 42, "तैंतालीस": 43, "चौवालीस": 44, "पैंतालीस": 45,
        "छियालीस": 46, "सैंतालीस": 47, "अड़तालीस": 48, "उनचास": 49,
        # 51-59
        "इक्यावन": 51, "बावन": 52, "तिरपन": 53, "चौवन": 54, "पचपन": 55,
        "छप्पन": 56, "सत्तावन": 57, "अट्ठावन": 58, "उनसठ": 59,
        # 61-69
        "इकसठ": 61, "बासठ": 62, "तिरसठ": 63, "चौंसठ": 64, "पैंसठ": 65,
        "छियासठ": 66, "सड़सठ": 67, "अड़सठ": 68, "उनहत्तर": 69,
        # 71-79
        "इकहत्तर": 71, "बहत्तर": 72, "तिहत्तर": 73, "चौहत्तर": 74, "पचहत्तर": 75,
        "छिहत्तर": 76, "सतहत्तर": 77, "अठहत्तर": 78, "उन्यासी": 79,
        # 81-89
        "इक्यासी": 81, "बयासी": 82, "तिरासी": 83, "चौरासी": 84, "पचासी": 85,
        "छियासी": 86, "सत्तासी": 87, "अट्ठासी": 88, "नवासी": 89,
        # 91-99
        "इक्यानवे": 91, "बानवे": 92, "तिरानवे": 93, "चौरानवे": 94, "पंचानवे": 95,
        "छियानवे": 96, "सत्तानवे": 97, "अट्ठानवे": 98, "निन्यानवे": 99,
        # Higher numbers
        "दो सौ": 200, "तीन सौ": 300, "चार सौ": 400, "पांच सौ": 500
    }
    return hindi_nums.get(word, None)

def extract_number_from_text(text, unit_words):
    """
    Extract numbers (digit or Hindi word) before unit_words.
    Supports large numbers like 100, 200, 300, etc.
    """
    max_number = 0
    
    # First try to find digit pattern (priority to digits)
    for unit in unit_words:
        # Match digit(s) followed by optional space and unit
        digit_match = re.search(r'(\d+)\s*' + re.escape(unit), text)
        if digit_match:
            num = int(digit_match.group(1))
            if num > max_number:
                max_number = num
    
    # If we found a digit, return it
    if max_number > 0:
        return max_number
    
    # Then try Hindi number words
    # Build comprehensive pattern for all Hindi numbers
    hindi_pattern = r'(एक|दो|तीन|चार|पांच|पाँच|पाच|छह|छः|सात|आठ|नौ|दस|ग्यारह|बारह|तेरह|चौदह|पंद्रह|सोलह|सत्रह|अठारह|उन्नीस|बीस|इक्कीस|बाईस|तेईस|चौबीस|पच्चीस|पचीस|छब्बीस|सत्ताईस|अट्ठाईस|उनतीस|तीस|इकतीस|बत्तीस|तैंतीस|चौंतीस|पैंतीस|छत्तीस|सैंतीस|अड़तीस|उनतालीस|चालीस|इकतालीस|बयालीस|तैंतालीस|चौवालीस|पैंतालीस|छियालीस|सैंतालीस|अड़तालीस|उनचास|पचास|इक्यावन|बावन|तिरपन|चौवन|पचपन|छप्पन|सत्तावन|अट्ठावन|उनसठ|साठ|इकसठ|बासठ|तिरसठ|चौंसठ|पैंसठ|छियासठ|सड़सठ|अड़सठ|उनहत्तर|सत्तर|इकहत्तर|बहत्तर|तिहत्तर|चौहत्तर|पचहत्तर|छिहत्तर|सतहत्तर|अठहत्तर|उन्यासी|अस्सी|इक्यासी|बयासी|तिरासी|चौरासी|पचासी|छियासी|सत्तासी|अट्ठासी|नवासी|नब्बे|इक्यानवे|बानवे|तिरानवे|चौरानवे|पंचानवे|छियानवे|सत्तानवे|अट्ठानवे|निन्यानवे|सौ)'
    
    for unit in unit_words:
        hindi_match = re.search(hindi_pattern + r'\s*' + re.escape(unit), text)
        if hindi_match:
            num = hindi_number_to_int(hindi_match.group(1))
            if num and num > max_number:
                max_number = num
    
    return max_number

def extract_timer_duration(text):
    """
    Extract hours, minutes, seconds from timer command.
    Enhanced to support all number formats and combinations.
    """
    hours = 0
    minutes = 0
    seconds = 0
    
    # Normalize common ASR variations
    text = text.replace("मिनिट", "मिनट")
    text = text.replace("सेकेंड", "सेकंड")
    text = text.replace("घंटा", "घंटे")
    
    # Handle English words transcribed in Devanagari
    text = text.replace("वन", "1")
    text = text.replace("टू", "2")
    text = text.replace("थ्री", "3")
    text = text.replace("फोर", "4")
    text = text.replace("फाइव", "5")
    text = text.replace("सिक्स", "6")
    text = text.replace("सेवन", "7")
    text = text.replace("एट", "8")
    text = text.replace("नाइन", "9")
    text = text.replace("टेन", "10")
    
    print(f"🔍 Parsing timer from: {text}")
    
    # === EXTRACT HOURS ===
    hour_words = ["घंटे", "घंटा", "घण्टे", "घण्टा", "ghante", "ghanta"]
    hours = extract_number_from_text(text, hour_words)
    if hours > 0:
        print(f"   ✓ Found hours: {hours}")
    
    # === EXTRACT MINUTES ===
    minute_words = ["मिनट", "मिनिट", "minute", "min"]
    minutes = extract_number_from_text(text, minute_words)
    if minutes > 0:
        print(f"   ✓ Found minutes: {minutes}")
    
    # === EXTRACT SECONDS ===
    second_words = ["सेकंड", "सेकेंड", "second", "sec"]
    seconds = extract_number_from_text(text, second_words)
    if seconds > 0:
        print(f"   ✓ Found seconds: {seconds}")
    
    total_seconds = hours * 3600 + minutes * 60 + seconds
    print(f"   📊 Total duration: {total_seconds}s ({hours}h {minutes}m {seconds}s)")
    
    return total_seconds, hours, minutes, seconds

def timer_countdown(timer_id, duration, hours, minutes, seconds):
    """Run timer countdown in separate thread"""
    global timers
    
    print(f"⏰ Timer #{timer_id} started: {hours}h {minutes}m {seconds}s ({duration}s total)")
    
    end_time = time.time() + duration
    
    with timer_lock:
        if timer_id in timers:
            timers[timer_id]['end_time'] = end_time
    
    while time.time() < end_time:
        # Check if timer still exists and is active
        with timer_lock:
            if timer_id not in timers or not timers[timer_id]['active']:
                print(f"⏰ Timer #{timer_id} was cancelled")
                return
        time.sleep(0.5)
    
    # Timer completed - check if still exists and is active (not cancelled)
    with timer_lock:
        if timer_id in timers and timers[timer_id]['active']:
            print(f"⏰ Timer #{timer_id} finished!")
            speak_hindi(f"टाइमर नंबर {timer_id} पूरा हो गया।")
            del timers[timer_id]

def start_timer(duration, hours, minutes, seconds):
    """Start a new timer and return its ID"""
    global timers, timer_counter
    
    with timer_lock:
        timer_counter += 1
        timer_id = timer_counter
        
        timers[timer_id] = {
            'active': True,
            'end_time': None,
            'total_seconds': duration,
            'hours': hours,
            'minutes': minutes,
            'seconds': seconds,
            'thread': None
        }
        
        thread = threading.Thread(
            target=timer_countdown, 
            args=(timer_id, duration, hours, minutes, seconds),
            daemon=True
        )
        timers[timer_id]['thread'] = thread
        thread.start()
        
        return timer_id

def cancel_timer(timer_id=None):
    """
    Cancel a specific timer or all timers if timer_id is None.
    Returns (success: bool, count: int)
    """
    global timers
    
    with timer_lock:
        if timer_id is not None:
            # Cancel specific timer
            if timer_id in timers:
                timers[timer_id]['active'] = False
                del timers[timer_id]
                print(f"⏰ Timer #{timer_id} cancelled")
                return True, 1
            else:
                print(f"⏰ Timer #{timer_id} not found")
                return False, 0
        else:
            # Cancel all timers
            count = len(timers)
            if count > 0:
                for tid in list(timers.keys()):
                    timers[tid]['active'] = False
                timers.clear()
                print(f"⏰ All {count} timer(s) cancelled")
                return True, count
            else:
                print(f"⏰ No active timers to cancel")
                return False, 0

def get_all_timers_status():
    """Get status of all active timers"""
    global timers
    
    with timer_lock:
        if not timers:
            return []
        
        timer_list = []
        current_time = time.time()
        
        for timer_id, timer_data in timers.items():
            if timer_data['active'] and timer_data['end_time'] is not None:
                remaining = int(timer_data['end_time'] - current_time)
                if remaining < 0:
                    remaining = 0
                
                hours = remaining // 3600
                minutes = (remaining % 3600) // 60
                seconds = remaining % 60
                
                timer_list.append({
                    'id': timer_id,
                    'hours': hours,
                    'minutes': minutes,
                    'seconds': seconds,
                    'total_remaining': remaining
                })
        
        # Sort by ID for consistent ordering
        timer_list.sort(key=lambda x: x['id'])
        return timer_list

def format_time_parts(hours, minutes, seconds):
    """Format time parts into Hindi string"""
    time_parts = []
    if hours > 0:
        time_parts.append(f"{hours} घंटे")
    if minutes > 0:
        time_parts.append(f"{minutes} मिनट")
    if seconds > 0:
        time_parts.append(f"{seconds} सेकंड")
    
    if time_parts:
        return " ".join(time_parts)
    else:
        return "कुछ ही सेकंड"

def extract_timer_number(text):
    """
    Extract timer number from cancellation command.
    Returns (timer_id: int|None, cancel_all: bool)
    
    Priority order:
    1. If explicit "all" keywords present (without "only" override) → cancel all
    2. If any number found in the text → cancel that specific timer
    3. Default → cancel all
    """
    original_text = text
    
    # Normalize English number words transcribed in Devanagari
    text = text.replace("वन", "1").replace("टू", "2").replace("थ्री", "3")
    text = text.replace("फोर", "4").replace("फाइव", "5")
    text = text.replace("सिक्स", "6").replace("सेवन", "7")
    text = text.replace("एट", "8").replace("नाइन", "9")
    text = text.replace("टेन", "10")
    
    # CRITICAL: Also convert Hindi number words to digits
    # Include multiple spelling variations that Vosk might produce
    hindi_to_digit = {
        # 1
        "एक": "1", "इक": "1", "एक्": "1",
        # 2
        "दो": "2", "दो": "2",
        # 3
        "तीन": "3", "तिन": "3", "तीं": "3",
        # 4
        "चार": "4", "चर": "4",
        # 5
        "पांच": "5", "पाँच": "5", "पाच": "5", "पंच": "5",
        # 6
        "छह": "6", "छः": "6", "छे": "6", "छ": "6",
        # 7
        "सात": "7", "सत": "7",
        # 8
        "आठ": "8", "अाठ": "8", "आठ": "8",
        # 9
        "नौ": "9", "नो": "9",
        # 10
        "दस": "10", "दश": "10",
        # 11-15
        "ग्यारह": "11", "ग्यारा": "11", "गयारह": "11",
        "बारह": "12", "बारा": "12",
        "तेरह": "13", "तेरा": "13",
        "चौदह": "14", "चौदा": "14",
        "पंद्रह": "15", "पंद्रा": "15", "पन्द्रह": "15"
    }
    
    for hindi, digit in hindi_to_digit.items():
        text = text.replace(hindi, digit)
    
    # Also check in both original and normalized
    text_lower = text.lower()
    
    print(f"🔍 ============ TIMER CANCELLATION ANALYSIS ============")
    print(f"🔍 Original text: '{original_text}'")
    print(f"🔍 Character codes: {[ord(c) for c in original_text[:50]]}")  # First 50 chars
    print(f"🔍 After Hindi→Digit conversion: '{text}'")
    print(f"🔍 Lowercase version: '{text_lower}'")
    
    # Check for "only/specific" keywords that indicate a single timer
    only_keywords = ["सिर्फ", "केवल", "बस", "sirf", "kewal", "only", "bas"]
    has_only_keyword = any(keyword in text_lower for keyword in only_keywords)
    print(f"🔍 Has 'only' keyword: {has_only_keyword}")
    
    # Check for "all timers" keywords - be very strict here
    all_keywords = ["सभी", "सारे", "सब ", " सब", "सारा", "सबको", "सारों", "sabhi", "saare", "sab "]
    has_all_keyword = False
    for keyword in all_keywords:
        if keyword in text or keyword in text_lower:
            has_all_keyword = True
            print(f"🔍 Found 'all' keyword: '{keyword}'")
            break
    
    # ===== SEARCH FOR TIMER NUMBERS (multiple patterns) =====
    found_timer_id = None
    
    print(f"🔍 Searching for timer number in text...")
    
    # Pattern 1: "टाइमर [number]" or "नंबर [number]" or "timer [number]" or "number [number]"
    pattern1 = re.search(r'(?:टाइमर|नंबर|timer|number)\s*(\d+)', text, re.IGNORECASE)
    if pattern1:
        found_timer_id = int(pattern1.group(1))
        print(f"🔍 ✓ Pattern 1 matched (टाइमर/नंबर + number): #{found_timer_id}")
    
    # Pattern 2: "[number] को" (object marker)
    if not found_timer_id:
        pattern2 = re.search(r'(\d+)\s*को', text)
        if pattern2:
            found_timer_id = int(pattern2.group(1))
            print(f"🔍 ✓ Pattern 2 matched (number + को): #{found_timer_id}")
    
    # Pattern 3: "को [number]" (reverse pattern)
    if not found_timer_id:
        pattern3 = re.search(r'को\s*(\d+)', text)
        if pattern3:
            found_timer_id = int(pattern3.group(1))
            print(f"🔍 ✓ Pattern 3 matched (को + number): #{found_timer_id}")
    
    # Pattern 4: "नम्बर [number]" or "नंबर [number]" (alternative spellings)
    if not found_timer_id:
        pattern4 = re.search(r'(?:नम्बर|नंबर)\s*(\d+)', text)
        if pattern4:
            found_timer_id = int(pattern4.group(1))
            print(f"🔍 ✓ Pattern 4 matched (नम्बर/नंबर + number): #{found_timer_id}")
    
    # Pattern 5: Any standalone number in the text (last resort)
    if not found_timer_id:
        pattern5 = re.search(r'(\d+)', text)
        if pattern5:
            found_timer_id = int(pattern5.group(1))
            print(f"🔍 ✓ Pattern 5 matched (standalone number): #{found_timer_id}")
    
    if not found_timer_id:
        print(f"🔍 ✗ NO TIMER NUMBER FOUND IN TEXT")
    
    print(f"🔍 Final found timer ID: {found_timer_id}")
    
    # ===== DECISION LOGIC =====
    
    # Case 1: Number found in text
    if found_timer_id is not None:
        # If we found a number, we cancel that specific timer
        # UNLESS there's an explicit "all" keyword without "only" override
        if has_all_keyword and not has_only_keyword:
            print(f"🔍 DECISION: Cancel ALL (explicit 'all' keyword overrides number)")
            print(f"🔍 =====================================================")
            return None, True
        else:
            print(f"🔍 DECISION: Cancel SPECIFIC timer #{found_timer_id}")
            print(f"🔍 =====================================================")
            return found_timer_id, False
    
    # Case 2: No number found, but has "only" keyword
    elif has_only_keyword:
        print(f"🔍 Has 'only' keyword but no timer number found")
        # Check if only one timer exists
        with timer_lock:
            if len(timers) == 1:
                timer_id = list(timers.keys())[0]
                print(f"🔍 DECISION: Cancel SPECIFIC timer #{timer_id} (only one exists)")
                print(f"🔍 =====================================================")
                return timer_id, False
            else:
                print(f"🔍 DECISION: Cancel ALL (ambiguous - multiple timers exist)")
                print(f"🔍 =====================================================")
                return None, True
    
    # Case 3: No number, no specific indicators - cancel all
    else:
        print(f"🔍 DECISION: Cancel ALL (no specific timer indicated)")
        print(f"🔍 =====================================================")
        return None, True

# ===================== DATE FUNCTION =====================

def get_current_date():
    """Get current date in Hindi format."""
    now = datetime.datetime.now()
    
    # Get day of week (0=Monday, 6=Sunday)
    day_of_week = now.weekday()
    day_name = HINDI_DAYS[day_of_week]
    
    # Get date and month
    date = now.day
    month = now.month
    month_name = HINDI_MONTHS[month]
    
    # Get year
    year = now.year
    
    # Format: "रविवार 9 फरवरी 2025"
    return f"{day_name} {date} {month_name} {year}"

# ===================== CALCULATOR FUNCTIONS =====================
def extract_numbers_and_operation(text):
    """
    Extract numbers and operation from Hindi/English text.
    """
    text_lower = text.lower()
    numbers = []
    operation = None
    
    # Split text into words
    words = text_lower.split()
    
    # Extract numbers and operation
    i = 0
    while i < len(words):
        word = words[i]
        
        # Check if it's a digit
        if word.isdigit():
            numbers.append(float(word))
            i += 1
            continue
        
        # Check if it's a Hindi number word
        if word in HINDI_NUMBERS:
            numbers.append(float(HINDI_NUMBERS[word]))
            i += 1
            continue
        
        # Check if it's an operation
        if word in OPERATIONS:
            operation = OPERATIONS[word]
            i += 1
            continue
        
        # Check for decimal numbers
        try:
            num = float(word)
            numbers.append(num)
            i += 1
            continue
        except ValueError:
            pass
        
        i += 1
    
    return numbers, operation

def number_to_hindi_words(num):
    """Convert a number to Hindi words for speaking."""
    # Handle decimals
    if isinstance(num, float) and not num.is_integer():
        integer_part = int(num)
        decimal_part = str(num).split('.')[1]
        result = number_to_hindi_words(integer_part) + " दशमलव "
        for digit in decimal_part:
            result += NUMBER_TO_HINDI.get(int(digit), str(digit)) + " "
        return result.strip()
    
    num = int(num)
    
    # Direct mapping for 0-30
    if num in NUMBER_TO_HINDI:
        return NUMBER_TO_HINDI[num]
    
    # For 31-99
    if 31 <= num <= 99:
        # Use digit representation for complex numbers
        return str(num)
    
    # For numbers > 100
    if num > 100:
        if num < 1000:
            hundreds = num // 100
            remainder = num % 100
            result = NUMBER_TO_HINDI.get(hundreds, str(hundreds)) + " सौ"
            if remainder > 0:
                result += " " + number_to_hindi_words(remainder)
            return result
        else:
            return str(num)
    
    return str(num)

def perform_calculation(numbers, operation):
    """Perform the calculation."""
    try:
        if operation is None:
            return None, "ऑपरेशन नहीं मिला"
        
        # Unary operations (square, cube)
        if operation in ["**2", "**3"]:
            if len(numbers) >= 1:
                result = numbers[0] ** (2 if operation == "**2" else 3)
                return result, None
            else:
                return None, "संख्या नहीं मिली"
        
        # Binary operations need 2 numbers
        if len(numbers) < 2:
            return None, "दो संख्याएं चाहिए"
        
        if operation == "+":
            result = numbers[0] + numbers[1]
        elif operation == "-":
            result = numbers[0] - numbers[1]
        elif operation == "*":
            result = numbers[0] * numbers[1]
        elif operation == "/":
            if numbers[1] == 0:
                return None, "शून्य से भाग नहीं हो सकता"
            result = numbers[0] / numbers[1]
        elif operation == "%":
            result = (numbers[0] / 100) * numbers[1]
        else:
            return None, "ऑपरेशन समझ में नहीं आया"
        
        return result, None
    
    except Exception as e:
        return None, f"गणना में त्रुटि"

def handle_calculation(text):
    """Main function to handle calculation requests."""
    numbers, operation = extract_numbers_and_operation(text)
    
    print(f"🔢 Numbers found: {numbers}, Operation: {operation}")
    
    if not numbers:
        return "मुझे संख्या नहीं मिली। कृपया फिर से कहें।"
    
    result, error = perform_calculation(numbers, operation)
    
    if error:
        return error
    
    if result is not None:
        hindi_result = number_to_hindi_words(result)
        
        # For complex results, show both Hindi and digits
        if result > 100 or (isinstance(result, float) and not result.is_integer()):
            return f"जवाब है {result}"
        else:
            return f"जवाब है {hindi_result}"
    
    return "माफ़ कीजिए, मैं गणना नहीं कर पाया।"

# ===================== UNIT CONVERTER FUNCTIONS =====================

def find_unit_category(unit):
    """Determine which category a unit belongs to."""
    if unit in LENGTH_UNITS:
        return "length", LENGTH_UNITS
    elif unit in WEIGHT_UNITS:
        return "weight", WEIGHT_UNITS
    elif unit in TIME_UNITS:
        return "time", TIME_UNITS
    return None, None

def extract_conversion_info(text):
    """Extract number, from_unit, and to_unit from conversion query."""
    text_lower = text.lower()
    words = text_lower.split()
    
    # Extract number
    number = None
    for word in words:
        if word.isdigit():
            number = float(word)
            break
        elif word in HINDI_NUMBERS:
            number = float(HINDI_NUMBERS[word])
            break
        else:
            try:
                number = float(word)
                break
            except ValueError:
                continue
    
    # Find all units in the text
    all_units = set(LENGTH_UNITS.keys()) | set(WEIGHT_UNITS.keys()) | set(TIME_UNITS.keys())
    found_units = []
    
    for word in words:
        if word in all_units:
            found_units.append(word)
    
    # Assign from_unit and to_unit (first found is from, second is to)
    from_unit = found_units[0] if len(found_units) > 0 else None
    to_unit = found_units[1] if len(found_units) > 1 else None
    
    return number, from_unit, to_unit

def convert_units(number, from_unit, to_unit):
    """Perform the actual unit conversion."""
    try:
        # Get categories for both units
        from_category, from_dict = find_unit_category(from_unit)
        to_category, to_dict = find_unit_category(to_unit)
        
        # Check if units are from the same category
        if from_category != to_category or from_category is None:
            return None, "अलग प्रकार की यूनिट का रूपांतरण नहीं हो सकता"
        
        # Convert: number * from_unit_factor / to_unit_factor
        # First convert to base unit, then to target unit
        base_value = number * from_dict[from_unit]
        result = base_value / to_dict[to_unit]
        
        return result, None
    
    except Exception as e:
        print(f"Conversion error: {e}")
        return None, "रूपांतरण में त्रुटि हुई"

def handle_conversion(text):
    """Main function to handle unit conversion."""
    number, from_unit, to_unit = extract_conversion_info(text)
    
    print(f"🔄 Conversion: {number} from '{from_unit}' to '{to_unit}'")
    
    # Validate inputs
    if number is None:
        return "संख्या नहीं मिली। कृपया फिर से कहें।"
    
    if from_unit is None or to_unit is None:
        return "यूनिट नहीं मिली। कृपया दोनों यूनिट बताएं।"
    
    # Perform conversion
    result, error = convert_units(number, from_unit, to_unit)
    
    if error:
        return error
    
    if result is not None:
        # Round to 2 decimal places
        result = round(result, 2)
        
        # Get display names
        from_display = UNIT_DISPLAY_NAMES.get(from_unit, from_unit)
        to_display = UNIT_DISPLAY_NAMES.get(to_unit, to_unit)
        
        return f"{number} {from_display} बराबर है {result} {to_display}"
    
    return "माफ़ कीजिए, मैं रूपांतरण नहीं कर पाया।"

# ===================== MUSIC PLAYER FUNCTIONS =====================

def play_random_song():
    try:
        songs = [f for f in os.listdir(SONG_FOLDER) if f.endswith(".mp3")]

        if not songs:
            speak_hindi("कोई गाना नहीं मिला।")
            return

        song = random.choice(songs)
        song_path = os.path.join(SONG_FOLDER, song)

        pygame.mixer.music.load(song_path)
        pygame.mixer.music.play()

        speak_hindi("गाना चला रहा हूँ।")

        print(f"🎵 Playing: {song}")

    except Exception as e:
        print("Music Error:", e)
        speak_hindi("गाना चलाने में समस्या आई।")

def stop_music():
    if pygame.mixer.music.get_busy():
        pygame.mixer.music.stop()
        speak_hindi("गाना बंद कर दिया।")
    else:
        speak_hindi("कोई गाना नहीं चल रहा है।")

# ===================== RECIPE DATABASE FUNCTIONALITY =====================

RECIPE_DATABASE_FILE = "recipes.json"
recipe_database = {}

RECIPE_MAPPINGS = {
    "पालक पनीर": "पालक पनीर", "palak paneer": "पालक पनीर", "palak": "पालक पनीर",
    "दाल मखनी": "दाल मखनी", "दाल मखानी": "दाल मखनी", "dal makhani": "दाल मखनी", "dal makhni": "दाल मखनी",
    "बिरयानी": "बिरयानी", "बिर्यानी": "बिरयानी", "biryani": "बिरयानी",
    "पनीर बटर मसाला": "पनीर बटर मसाला", "बटर पनीर": "पनीर बटर मसाला", "paneer butter masala": "पनीर बटर मसाला",
    "छोले": "छोले", "छोला": "छोले", "chole": "छोले", "chhole": "छोले",
    "आलू गोभी": "आलू गोभी", "aloo gobi": "आलू गोभी", "alu gobi": "आलू गोभी",
    "मटर पनीर": "मटर पनीर", "matar paneer": "मटर पनीर", "mutter paneer": "मटर पनीर",
    "राजमा": "राजमा", "rajma": "राजमा",
    "खिचड़ी": "खिचड़ी", "khichdi": "खिचड़ी", "khichri": "खिचड़ी",
    "सांभर": "सांभर", "साम्भर": "सांभर", "sambar": "सांभर", "sambhar": "सांभर",
}

RECIPE_NOISE_WORDS = [
    "का", "की", "के", "को", "में", "से", "है", "हैं",
    "रेसिपी", "recipe", "बनाना", "बनाओ", "बताओ", "बताइए",
    "बनाने", "विधि", "तरीका", "कैसे", "सिखाओ", "बनाएं",
    "banao", "batao", "banana", "kaise", "tarika", "vidhi",
    "और", "and", "please", "जी",
]
def load_recipe_database():
    global recipe_database
    try:
        with open(RECIPE_DATABASE_FILE, 'r', encoding='utf-8') as f:
            recipe_database = json.load(f)
        print(f"✅ Loaded {len(recipe_database)} recipes from {RECIPE_DATABASE_FILE}")
    except FileNotFoundError:
        print(f"⚠️ Warning: {RECIPE_DATABASE_FILE} not found. Recipe functionality will not work.")
        recipe_database = {}
    except json.JSONDecodeError:
        print(f"⚠️ Warning: {RECIPE_DATABASE_FILE} is not valid JSON. Recipe functionality will not work.")
        recipe_database = {}

def _clean_recipe_text(text):
    text = text.lower().strip()
    text = re.sub(r"[,،?।!;:]", " ", text)
    words = text.split()
    cleaned = [w for w in words if w not in RECIPE_NOISE_WORDS]
    return " ".join(cleaned)

def _match_single_dish(cleaned_text):
    if not cleaned_text:
        return None
    if cleaned_text in recipe_database:
        return cleaned_text
    for variant, canonical in sorted(RECIPE_MAPPINGS.items(), key=lambda x: -len(x[0])):
        if variant.lower() in cleaned_text:
            return canonical
    for key in recipe_database:
        if key.lower() in cleaned_text:
            return key
    return None

def extract_dish_names_from_query(text):
    parts = re.split(r"[,،]\s*|और\s*|and\s+", text, flags=re.IGNORECASE)
    found = []
    for part in parts:
        key = _match_single_dish(_clean_recipe_text(part))
        if key and key not in found:
            found.append(key)
    if not found:
        key = _match_single_dish(_clean_recipe_text(text))
        if key:
            found.append(key)
    return found

def speak_single_recipe(dish_key):
    if dish_key not in recipe_database:
        speak_hindi(f"माफ़ कीजिए, '{dish_key}' की रेसिपी मेरे पास नहीं है।")
        return
    data = recipe_database[dish_key]
    print(f"🍳 Speaking recipe for: {dish_key}")

    speak_hindi(f"{dish_key} की रेसिपी। यह {data.get('servings', '4 लोगों के लिए')} है।")
    time.sleep(0.3)

    if "prep_time" in data:
        speak_hindi(f"तैयारी का समय: {data['prep_time']}। पकाने का समय: {data.get('cook_time', 'लगभग 30 मिनट')}।")
        time.sleep(0.3)

    ingredients = data.get("ingredients", [])
    if ingredients:
        speak_hindi("सामग्री: " + ", ".join(ingredients) + "।")
        time.sleep(0.4)

    steps = data.get("steps", [])
    if steps:
        speak_hindi("अब बनाने की विधि सुनिए।")
        time.sleep(0.3)
        for i, step in enumerate(steps, 1):
            speak_hindi(f"चरण {i}: {step}")
            time.sleep(0.4)

    if "tips" in data:
        speak_hindi(f"खास सुझाव: {data['tips']}")

    speak_hindi(f"{dish_key} बनकर तैयार है। बनाइए और खाइए।")
    print(f"✅ Recipe spoken for: {dish_key}")

def handle_recipe_query(text):
    if not recipe_database:
        speak_hindi("माफ़ कीजिए, रेसिपी डेटाबेस लोड नहीं हो पाया।")
        return
    dish_names = extract_dish_names_from_query(text)
    if not dish_names:
        speak_hindi("माफ़ कीजिए, मुझे डिश का नाम समझ नहीं आया। जैसे कहें: पालक पनीर की रेसिपी बताओ।")
        return
    print(f"🍳 Recipe query for: {dish_names}")
    for dish_key in dish_names:
        speak_single_recipe(dish_key)
        if len(dish_names) > 1:
            time.sleep(0.5)
    print(f"✅ Recipe intent handled for: {dish_names}")

# ===================== DHT SENSOR =====================

def get_dht_reading():
    if not DHT_AVAILABLE or dht_sensor is None:
        return None, None
    
    for attempt in range(5):      # try up to 5 times
        try:
            temp = dht_sensor.temperature
            hum = dht_sensor.humidity
            if temp is not None and hum is not None:
                return temp, hum
            time.sleep(1)         # wait between retries
        except Exception as e:
            print(f"❌ DHT attempt {attempt+1} error: {e}")
            time.sleep(1)
    
    return None, None             # all retries failed
    
def handle_humidity_intent():
    temp, hum = get_dht_reading()
    if temp is None or hum is None:
        speak_hindi("माफ़ कीजिए, सेंसर से डेटा नहीं मिल पाया।")
        return
    s = str(temp)
    if "." in s:
        i, d = s.split(".")
        temp_spoken = i if d == "0" else f"{i} दशमलव {d}"
    else:
        temp_spoken = s
    speak_hindi(f"तापमान {temp_spoken} डिग्री सेल्सियस है, और नमी {int(round(hum))} प्रतिशत है।")

# ===================== CLASSIFIER SETUP =====================
modelpath=r"/home/raspi/.cache/huggingface/hub/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots/e8f8c211226b894fcb81acc59f3b34ba3efd5f42"

# Load Sentence Transformer (lightweight multilingual model)
st_model = SentenceTransformer(
    modelpath,
    local_files_only=True
)


# Load trained classifier (trained separately on intent_dataset.csv)/home/raspi/arm_project_12/models
intent_classifier = joblib.load("/home/raspi/arm_project_12/models/intent_model.pkl")

def classify_intent(text):
    emb = st_model.encode([text])
    intent = intent_classifier.predict(emb)[0]
    confidence = max(intent_classifier.predict_proba(emb)[0])
    return intent, confidence

def hybrid_intent_detection(text):
    intent, confidence = classify_intent(text)
    if confidence >= 0.35:
        print(f"✅ Classifier intent:{intent} (confidence {confidence:.2f})")
        return intent, False
    else:
        print(f"⚠️ Low confidence ({confidence:.2f})")
        return None, True

# ===================== VOSK ASR SETUP =====================

MODEL_PATH = r"/home/raspi/arm_project_12/Vosk/vosk-model-small-hi-0.22/vosk-model-small-hi-0.22"
model = Model(MODEL_PATH)
#rec = KaldiRecognizer(model, 16000)
rec = KaldiRecognizer(model, 16000)
p = pyaudio.PyAudio()

stream = p.open(
    format=pyaudio.paInt16,
    channels=1,
    rate=16000,
    input=True,
    input_device_index=5,    # 'default' device — uses plughw via asound.conf
    frames_per_buffer=8000
)
stream.start_stream()
print("Using default device (plughw via asound.conf)")
# Pin sounddevice output to bcm2835 headphones (3.5mm jack) = device index 0
sd.default.device = (2, 0)  # (input=USB mic, output=3.5mm jack)
# Load jokes before starting
load_jokes()

# Load facts before starting
load_facts()

# Load riddles before starting
load_riddles()

# Load FAQs before starting
load_faqs()

# Load dictionary before starting
load_dictionary()

# Load List before starting
load_lists()

# Load calendar before starting
load_calendar()

# Load fish database before starting
load_fish_database()

# Load crop database before starting
load_crop_database()

# Load recipe database before starting
load_recipe_database()

advisor = FarmingAdvisor(speak_fn=speak_hindi, intent_fn=hybrid_intent_detection, nlp_fn=analyze_text)

# ── Weather DB + auto-sync startup ───────────────────────────────────────────
weather_db = WeatherDB("weather_data.db")
weather_sync = WeatherSyncService(WEATHER_LATITUDE, WEATHER_LONGITUDE, WEATHER_LOCATION, weather_db)
if is_online():
    logger.info("Internet available — doing initial weather sync…")
    weather_sync.sync_now()
else:
    logger.info("Offline — weather will use cached data if available.")
weather_sync.start()   # background refresh every 6 hours


print("🎙️ राजू सो रहा है... (Say wake word)")

# ===================== MAIN LOOP =====================

resample_state = None
while True:
    data = stream.read(8000, exception_on_overflow=False)
    if rec.AcceptWaveform(data):
        result = json.loads(rec.Result())
        text = result.get("text", "")
        if not text:
            if time.time() - last_wake_time > WAKE_TIMEOUT:
                assistant_awake = False
                GPIO.output(RAJU_LED, GPIO.LOW)
                # If assistant sleeps mid-riddle, clear the dangling state
                if awaiting_riddle_answer:
                    awaiting_riddle_answer = False
                    current_riddle = None
                    current_answer = None
                    print("🧩 Riddle state cleared (assistant timed out)")
                print("😴")
            continue

        text = normalizer.normalize(text)
        print(f"👤 User: {text}")

        # ---------------- WAKE WORD ----------------
        if not assistant_awake:
            if is_wake_word(text):
                assistant_awake = True
                GPIO.output(RAJU_LED, GPIO.HIGH)
                last_wake_time = time.time()
                speak_hindi("हाँ, बताइए।")
            else :
                continue
        last_wake_time = time.time()
        # ---------------- RIDDLE ANSWER INTERCEPT ----------------
        # This MUST run before intent detection.
        # When we are waiting for the user's riddle answer, any speech
        # is treated as an answer – we bypass the entire NLP pipeline
        # so the ML classifier cannot misroute it.
        if awaiting_riddle_answer and current_answer:
            handle_riddle_answer(text)
            last_wake_time = time.time()
            continue
        #----------------- FARMING ADVISOR INTERCEPT ----------------
        if advisor.session_active:
            advisor.handle(text); 
            last_wake_time = time.time(); 
            continue


        # ---------------- NLP ----------------
        lemmas = analyze_text(text)
        print("🔍 Lemmas:", lemmas)

        # ---------------- HYBRID INTENT DETECTION ----------------
        intent, is_low_conf = hybrid_intent_detection(text)

        # ---------------- LOW CONFIDENCE HANDLING ----------------

        if is_low_conf or intent == "none":
            low_conf_count += 1

            if low_conf_count < LOW_CONF_LIMIT:
                speak_hindi(CLARIFY_PROMPT)
                awaiting_clarification = True
                #last_wake_time = time.time()
                continue

            else:
                speak_hindi(OUT_OF_SCOPE)
                low_conf_count = 0
                awaiting_clarification = False
                assistant_awake = False
                GPIO.output(RAJU_LED, GPIO.LOW)
                continue

        # ---------------- CONFIDENT INTENT ----------------

        low_conf_count = 0
        awaiting_clarification = False

        # ---------------- ACTIONS ----------------
        if intent == "calc":
            response = handle_calculation(text)
            speak_hindi(response)
            last_wake_time = time.time()

        elif intent == "unit_convert":
            response = handle_conversion(text)
            speak_hindi(response)
            last_wake_time = time.time()

        elif intent == "date":
            date_str = get_current_date()
            speak_hindi(f"आज {date_str} है।")
            last_wake_time = time.time()

        elif intent == "परिचय":
            # Introduce the assistant and list its capabilities
            print(f"👋 INTRODUCTION INTENT TRIGGERED!")
            handle_introduction()
            last_wake_time = time.time()
            
        elif intent == "समय":
            now = datetime.datetime.now().strftime("%H:%M")
            speak_hindi(f"अभी समय {now} है।")
            last_wake_time = time.time()

        elif intent == "मौसम":
            # Routed to weather module — ML model detected the intent
            print(f"🌤️ WEATHER INTENT TRIGGERED!")
            handle_weather_intent(text)
            last_wake_time = time.time()

        elif intent == "लाइट":
            action = detect_action(lemmas)
            if action == "OFF":
                speak_hindi("लाइट बंद कर दी गई है।")
                GPIO.output(LIGHT_LED, GPIO.LOW)
            else:
                speak_hindi("लाइट चालू कर दी गई है।")
                GPIO.output(LIGHT_LED, GPIO.HIGH)

            last_wake_time = time.time()

        elif intent == "अलार्म":
            # Handle alarm setting
            print(f"⏰ ALARM INTENT TRIGGERED!")
            hour, minute = extract_alarm_time(text)
            
            if hour is not None:
                alarm_id = schedule_alarm(hour, minute)
                speak_hindi(f"{hour:02d} बजकर {minute:02d} मिनट का अलार्म नंबर {alarm_id} सेट कर दिया।")
            else:
                speak_hindi("माफ़ कीजिए, मैं अलार्म का समय नहीं समझ पाया।")
            last_wake_time = time.time()
        
        elif intent == "अलार्म_स्थिति":
            # Check alarm status
            print(f"🔍 Checking alarm status...")
            alarm_list = get_all_alarms_status()
            
            if alarm_list:
                if len(alarm_list) == 1:
                    # Single alarm
                    a = alarm_list[0]
                    speak_hindi(f"अलार्म नंबर {a['id']}, {a['hour']:02d} बजकर {a['minute']:02d} मिनट पर बजेगा।")
                else:
                    # Multiple alarms
                    speak_hindi(f"{len(alarm_list)} अलार्म सेट हैं।")
                    time.sleep(0.5)
                    for a in alarm_list[:3]:  # Speak details of first 3 alarms
                        speak_hindi(f"अलार्म {a['id']}: {a['hour']:02d} बजकर {a['minute']:02d} मिनट।")
                        time.sleep(0.3)
            else:
                speak_hindi("कोई अलार्म सेट नहीं है।")
            last_wake_time = time.time()
        
        elif intent == "अलार्म_बंद":
            # Cancel alarm(s) - use the extraction function
            print(f"🔕 Alarm cancellation triggered")
            
            alarm_id, cancel_all = extract_alarm_number(text)
            
            if not cancel_all and alarm_id is not None:
                # Cancel specific alarm
                success, count = cancel_alarm(alarm_id)
                if success:
                    speak_hindi(f"अलार्म नंबर {alarm_id} बंद कर दिया।")
                else:
                    speak_hindi(f"अलार्म नंबर {alarm_id} नहीं मिला।")
            else:
                # Cancel all alarms
                success, count = cancel_alarm(None)
                if success:
                    if count == 1:
                        speak_hindi("अलार्म बंद कर दिया।")
                    else:
                        speak_hindi(f"सभी {count} अलार्म बंद कर दिए।")
                else:
                    speak_hindi("कोई अलार्म सेट नहीं है।")
            last_wake_time = time.time()
        
        elif intent == "तथ्य":
            # Get and speak a random fact
            print(f"💡 FACT INTENT TRIGGERED!")
            print(f"   Facts available: {len(facts_list)}")
            fact = get_random_fact()
            print(f"   Selected fact: {fact[:60]}...")
            speak_hindi(fact)
            last_wake_time = time.time()

        elif intent == "टाइमर":
            duration, hours, minutes, seconds = extract_timer_duration(text)
            
            if duration > 0:
                timer_id = start_timer(duration, hours, minutes, seconds)
                time_str = format_time_parts(hours, minutes, seconds)
                speak_hindi(f"{time_str} का टाइमर नंबर {timer_id} शुरू कर दिया।")
            else:
                speak_hindi("माफ़ कीजिए, मैं टाइमर का समय नहीं समझ पाया।")
            last_wake_time = time.time()
            
        elif intent == "टाइमर_स्थिति":
            print(f"🔍 Checking timer status...")
            timer_list = get_all_timers_status()
            
            if timer_list:
                if len(timer_list) == 1:
                    # Single timer
                    t = timer_list[0]
                    time_str = format_time_parts(t['hours'], t['minutes'], t['seconds'])
                    speak_hindi(f"टाइमर नंबर {t['id']} में {time_str} बाकी है।")
                else:
                    # Multiple timers
                    speak_hindi(f"{len(timer_list)} टाइमर चल रहे हैं।")
                    time.sleep(0.5)
                    for t in timer_list[:3]:  # Speak details of first 3 timers
                        time_str = format_time_parts(t['hours'], t['minutes'], t['seconds'])
                        speak_hindi(f"टाइमर {t['id']}: {time_str} बाकी।")
                        time.sleep(0.3)
            else:
                speak_hindi("कोई टाइमर चालू नहीं है।")
            last_wake_time = time.time()
            
        elif intent == "टाइमर_बंद":
            # Enhanced timer cancellation logic
            print(f"\n{'='*70}")
            print(f"🔍 RAW CANCELLATION COMMAND FROM VOSK:")
            print(f"👤 User said: '{text}'")
            print(f"{'='*70}\n")
            
            timer_id, cancel_all = extract_timer_number(text)
            
            print(f"\n{'='*70}")
            print(f"🔍 FINAL DECISION: timer_id={timer_id}, cancel_all={cancel_all}")
            print(f"{'='*70}\n")
            
            if not cancel_all and timer_id is not None:
                # Cancel specific timer
                print(f"⏰ Attempting to cancel SPECIFIC timer #{timer_id}")
                success, count = cancel_timer(timer_id)
                if success:
                    speak_hindi(f"टाइमर नंबर {timer_id} बंद कर दिया।")
                else:
                    speak_hindi(f"टाइमर नंबर {timer_id} नहीं मिला।")
            else:
                # Cancel all timers
                print(f"⏰ Attempting to cancel ALL timers")
                success, count = cancel_timer(None)
                if success:
                    if count == 1:
                        speak_hindi("टाइमर बंद कर दिया।")
                    else:
                        speak_hindi(f"सभी {count} टाइमर बंद कर दिए।")
                else:
                    speak_hindi("कोई टाइमर चालू नहीं है।")
            last_wake_time = time.time()

        elif intent == "जोक":
            # Get and speak a random joke
            print(f"🎭 JOKE INTENT TRIGGERED!")
            print(f"   Jokes available: {len(jokes_list)}")
            joke = get_random_joke()
            print(f"   Selected joke: {joke[:50]}...")
            speak_hindi(joke)
            last_wake_time = time.time()
        
        elif intent == "पहेली":
            # Get and speak a random riddle, then wait for answer
            
            print(f"🧩 RIDDLE INTENT TRIGGERED!")
            print(f"   Riddles available: {len(riddles_list)}")
            question, answer = get_random_riddle()
            print(f"   Selected riddle: {question[:50]}...")
            print(f"   Correct answer: {answer}")
            
            # Store current riddle info globally
            current_riddle = question
            current_answer = answer
            awaiting_riddle_answer = True
            
            # Speak only the question
            speak_hindi(question)
            last_wake_time = time.time()
        
        elif intent == "शब्दकोश":
            # Handle dictionary queries
            print(f"📖 DICTIONARY INTENT TRIGGERED!")
            handle_dictionary_query(text)
            last_wake_time = time.time()
            
        elif intent == "faq":
            handle_faq(text)
            last_wake_time = time.time()

        elif intent == "list_create":
            list_name = extract_list_name(text)
            create_list(list_name)
            last_wake_time = time.time()

        elif intent == "list_add":
            list_name, item = extract_list_and_item(text)
            add_to_list(list_name, item)
            last_wake_time = time.time()

        elif intent == "list_read":
            list_name = extract_list_name(text)
            read_list(list_name)
            last_wake_time = time.time()

        elif intent == "list_remove":
            list_name, item = extract_list_and_item_r(text)
            remove_from_list(list_name, item)
            last_wake_time = time.time()

        elif intent == "calendar_today":
            get_today_events()
            last_wake_time = time.time()

        elif intent == "calendar_add":
            date_str, event = extract_date_and_event(text)
            add_event(date_str, event)
            last_wake_time = time.time()

        elif intent == "calendar_date_query":
            get_events_by_date(text)
            last_wake_time = time.time()

        elif intent == "संगीत":
            # Stop commands
            if any(word in lemmas for word in ["बंद", "बन्द", "बनद", "बान्द", "बांद", "बंद्ड",
            "बंदू", "बंदु", "बन्द्ड", "बांन्द", "बनंद", "बन्दू", "बंदो", "बन्दो", "बांदो", "बनदो", "बन्द्द", "बंद्ज", "बांन्दो",
            "बनन्द", "रोक", "रोको", "रोकू", "रोक्क", "रोकु", "रोक्को", "रोकोo", "रोग", "रोकौ", "रोक्ज", "रोक्स", "रोक्ड",
            "रोक्द", "रुक", "रुको", "रुक्क", "रुकू", "रुकु", "रुकौ", "स्टॉप", "स्टाप", "स्टोप", "स्टॉप्प", "स्टोप्प", "स्टाप्प",
            "इस्टॉप", "इस्टाप", "इस्टोप", "सटॉप", "सटाप", "सटोप", "स्टोफ", "स्टाफ", "स्टोप्फ", "स्टोब", "स्टाब", "स्टोपब"]):
                stop_music()
                continue
            # Play command
            play_random_song()
            last_wake_time = time.time()

        elif intent == "रेसिपी":
            print(f"🍳 RECIPE INTENT TRIGGERED!")
            handle_recipe_query(text)
            last_wake_time = time.time()

        elif intent == "फसल_जानकारी":
            # Handle crop database queries
            print(f"🌾 CROP DATABASE INTENT TRIGGERED!")
            handle_crop_database_query(text)
            last_wake_time = time.time()
        
        elif intent == "मछली_जानकारी":
            # Handle fish database queries
            print(f"🐟 FISH DATABASE INTENT TRIGGERED!")
            handle_fish_database_query(text)
            last_wake_time = time.time()
        
        elif intent == "farming_advice":
            advisor.start_session()
            last_wake_time = time.time()

        elif intent == "उमस":
            handle_humidity_intent()
            last_wake_time = time.time()

        elif intent == "none":
            speak_hindi("माफ़ कीजिए, मैं समझ नहीं पाया।")
            last_wake_time = time.time()

        elif intent == "exit":
            speak_hindi("ठीक है, फिर मिलते हैं।")
            assistant_awake = False
            GPIO.output(RAJU_LED, GPIO.LOW)
            continue

        elif any(x in lemmas for x in EXIT_WORDS):
            speak_hindi("ठीक है, फिर मिलते हैं।")
            assistant_awake = False
            GPIO.output(RAJU_LED, GPIO.LOW)
            continue

        else:
            speak_hindi("माफ़ कीजिए, मैं समझ नहीं पाया।")
            last_wake_time = time.time()


