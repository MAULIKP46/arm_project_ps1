import time
import re
import logging
from typing import Callable, Optional, Tuple

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# INITIATION KEYWORDS  (fuzzy-matched by the main wake-word layer)
# ─────────────────────────────────────────────────────────────────────────────
FARMING_INITIATION_WORDS = [
    # Hindi
    "खेती", "खेत", "फसल", "उपज", "किसान", "बुवाई", "कटाई",
    "सिंचाई", "मिट्टी", "खाद", "कृषि", "अनाज", "सब्जी",
    "फल", "बाग", "बागवानी", "पैदावार", "लाभ", "कमाई",
    # Phrase fragments Vosk might return
    "खेती बाड़ी", "फसल उगाना", "अच्छी फसल",
]


# ─────────────────────────────────────────────────────────────────────────────
# KNOWLEDGE BASE  – personalised advice lookup table
# ─────────────────────────────────────────────────────────────────────────────

# Crop → {soil_preference, water_need, intercrop, rotation, sustainable_tip}
CROP_ADVICE = {
    "गेहूं": {
        "soil": ["दोमट", "चिकनी दोमट"],
        "water": "मध्यम",
        "intercrop": "सरसों या चना",
        "rotation": "धान → गेहूं → मूंग",
        "organic_tip": "हरी खाद के रूप में ढैंचा बोएं।",
        "yield_tip": "बुवाई से पहले बीज उपचार करें और उचित दूरी रखें।",
        "sustainability": "जल-बचत सिंचाई (drip/sprinkler) अपनाएं।",
    },
    "धान": {
        "soil": ["चिकनी", "दोमट"],
        "water": "अधिक",
        "intercrop": "मूंग या लोबिया",
        "rotation": "गेहूं → धान → दलहन",
        "organic_tip": "फसल कटाई के बाद पराली को जलाएं नहीं, खेत में मिलाएं।",
        "yield_tip": "SRI (System of Rice Intensification) विधि अपनाएं।",
        "sustainability": "वैकल्पिक गीला-सूखा (AWD) सिंचाई से 30% पानी बचाएं।",
    },
    "मक्का": {
        "soil": ["दोमट", "बलुई दोमट"],
        "water": "मध्यम",
        "intercrop": "अरहर या सोयाबीन",
        "rotation": "मक्का → गेहूं → मूंग",
        "organic_tip": "वर्मीकम्पोस्ट का उपयोग करें।",
        "yield_tip": "हाइब्रिड बीज और उचित नाइट्रोजन प्रबंधन जरूरी है।",
        "sustainability": "फसल अवशेष मल्चिंग से नमी बनाए रखें।",
    },
    "चना": {
        "soil": ["दोमट", "काली मिट्टी"],
        "water": "कम",
        "intercrop": "गेहूं या सरसों",
        "rotation": "गेहूं → चना → मक्का",
        "organic_tip": "राइजोबियम कल्चर से बीज उपचार नाइट्रोजन की जरूरत कम करता है।",
        "yield_tip": "फली में दाना भरते समय एक हल्की सिंचाई दें।",
        "sustainability": "दलहनी होने से मिट्टी में नाइट्रोजन बढ़ती है।",
    },
    "सोयाबीन": {
        "soil": ["दोमट", "काली मिट्टी"],
        "water": "मध्यम",
        "intercrop": "मक्का या ज्वार",
        "rotation": "सोयाबीन → गेहूं → चना",
        "organic_tip": "ब्रैडीराइजोबियम जैव उर्वरक अवश्य लगाएं।",
        "yield_tip": "बीज की उचित गहराई (3-4 सेमी) और दूरी रखें।",
        "sustainability": "कीट नियंत्रण के लिए नीम तेल स्प्रे करें।",
    },
    "सरसों": {
        "soil": ["दोमट", "बलुई दोमट"],
        "water": "कम-मध्यम",
        "intercrop": "गेहूं या चना",
        "rotation": "सरसों → गेहूं → मूंग",
        "organic_tip": "गोबर की खाद और कम्पोस्ट का उपयोग करें।",
        "yield_tip": "फूल आने पर सिंचाई जरूरी है।",
        "sustainability": "तेल निकालने के बाद खली वापस खेत में डालें।",
    },
    "आलू": {
        "soil": ["बलुई दोमट", "दोमट"],
        "water": "मध्यम-अधिक",
        "intercrop": "मेथी या पालक",
        "rotation": "आलू → गेहूं → मक्का",
        "organic_tip": "कटाई के बाद हरी खाद बोएं।",
        "yield_tip": "बीज आलू का आकार 30-40 ग्राम उपयुक्त रहता है।",
        "sustainability": "ड्रिप सिंचाई से रोग कम और उपज अधिक।",
    },
    "टमाटर": {
        "soil": ["दोमट", "काली मिट्टी"],
        "water": "मध्यम",
        "intercrop": "गेंदा (marigold) – कीट दूर रखता है",
        "rotation": "टमाटर → दलहन → अनाज",
        "organic_tip": "जैविक कीटनाशक (जैसे ट्राइकोडर्मा) का प्रयोग करें।",
        "yield_tip": "सहारा देने से (staking) उपज 20-30% बढ़ती है।",
        "sustainability": "ड्रिप सिंचाई और मल्चिंग आवश्यक।",
    },
    "प्याज": {
        "soil": ["दोमट", "काली मिट्टी"],
        "water": "मध्यम",
        "intercrop": "गाजर या मेथी",
        "rotation": "प्याज → दलहन → अनाज",
        "organic_tip": "कम्पोस्ट खाद मिट्टी में मिलाएं।",
        "yield_tip": "रोपाई से 15 दिन पहले खेत तैयार करें।",
        "sustainability": "पत्ती गिरने के बाद ही खुदाई करें।",
    },
    "मूंग": {
        "soil": ["दोमट", "बलुई दोमट"],
        "water": "कम",
        "intercrop": "ज्वार या मक्का",
        "rotation": "गेहूं → मूंग → धान",
        "organic_tip": "राइजोबियम कल्चर से उपज और मिट्टी दोनों सुधरते हैं।",
        "yield_tip": "60-65 दिन में फलियाँ पककर तैयार हो जाती हैं।",
        "sustainability": "खरीफ में हरी खाद के रूप में भी उगाएं।",
    },
}

# Soil type → general advice
SOIL_ADVICE = {
    "दोमट":         "दोमट मिट्टी लगभग सभी फसलों के लिए उत्तम है। नमी अच्छी बनी रहती है।",
    "काली":         "काली मिट्टी नमी अधिक समय तक रोकती है। जल निकासी पर ध्यान दें।",
    "काली मिट्टी": "काली मिट्टी नमी अधिक समय तक रोकती है। जल निकासी पर ध्यान दें।",
    "बलुई":         "बलुई मिट्टी में जल्दी पानी निकल जाता है। जैविक खाद डालना जरूरी है।",
    "बलुई दोमट":   "बलुई दोमट मिट्टी में जैविक पदार्थ मिलाकर उर्वरता बढ़ाएं।",
    "लाल":          "लाल मिट्टी में लोहा अधिक होता है। माइक्रोन्यूट्रिएंट उपचार जरूरी।",
    "लाल मिट्टी":  "लाल मिट्टी में लोहा अधिक होता है। माइक्रोन्यूट्रिएंट उपचार जरूरी।",
    "चिकनी":        "चिकनी मिट्टी में पानी भरने की समस्या हो सकती है। मेड-बंधान करें।",
    "पथरीली":       "पथरीली मिट्टी में जैविक पदार्थ बढ़ाएं और छोटे खेत बनाएं।",
}

# Irrigation → advice
IRRIGATION_ADVICE = {
    "नहर":       "नहर सिंचाई सस्ती है लेकिन पानी की मात्रा नियंत्रित करें।",
    "कुआं":      "कुएं से सिंचाई में पानी का सोच-समझकर उपयोग करें।",
    "बोरवेल":    "बोरवेल से भूजल स्तर घटता है। ड्रिप सिंचाई से 40-60% पानी बचाएं।",
    "तालाब":     "तालाब का पानी वर्षा आधारित है। जल संचयन संरचनाएं बनाएं।",
    "बारिश":     "वर्षा आधारित खेती में मेड़बंदी और जल संचयन बहुत जरूरी है।",
    "वर्षा":     "वर्षा आधारित खेती में मेड़बंदी और जल संचयन बहुत जरूरी है।",
    "ड्रिप":     "ड्रिप सिंचाई सबसे कुशल विधि है। पानी और उर्वरक दोनों बचते हैं।",
    "स्प्रिंकलर": "स्प्रिंकलर सिंचाई फव्वारा विधि से जल की बचत होती है।",
    "नहीं":      "सिंचाई सुविधा नहीं है तो वर्षा आधारित फसलें जैसे मूंग, अरहर, ज्वार उगाएं।",
}

# Budget → fertilizer & input strategy
BUDGET_ADVICE = {
    "कम":    "कम बजट में जैविक खेती सर्वोत्तम है: गोबर खाद, नीम खली, जैव कीटनाशक।",
    "मध्यम": "मध्यम बजट में जैविक और रासायनिक खाद का संतुलित उपयोग करें।",
    "अधिक":  "अधिक बजट में उन्नत बीज, सूक्ष्म पोषक तत्व और ड्रिप सिंचाई में निवेश करें।",
}

# Sustainability pillars always mentioned at the end
SUSTAINABILITY_TIPS = [
    "फसल चक्र अपनाएं – इससे मिट्टी की उर्वरता बनी रहती है।",
    "साथी फसलें (intercropping) से कीट नियंत्रण और अतिरिक्त आय दोनों मिलते हैं।",
    "वर्षा जल संचयन से सूखे में भी फसल बचाई जा सकती है।",
    "जैविक खाद से मिट्टी में कार्बन बढ़ता है और दीर्घकालिक उपज बेहतर होती है।",
    "समेकित कीट प्रबंधन (IPM) से रासायनिक दवाओं का खर्च कम करें।",
]


# ─────────────────────────────────────────────────────────────────────────────
# HELPER – extract numbers (acres/bigha/hectare) from Hindi speech
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# PHONETIC / SPELLING-ERROR NORMALISER
# Maps common Vosk mis-transcriptions, spelling variants, and mispronunciations
# to their canonical Hindi forms BEFORE any keyword matching occurs.
# ─────────────────────────────────────────────────────────────────────────────

# Each entry: (regex_pattern, replacement)
# Patterns are tried in order; use word-boundary anchors where useful.
_NORMALISE_RULES: list = [
    # ── Number words ──────────────────────────────────────────────────────────
    # साढ़े / सारे variants
    (r"\bसाढे\b",   "साढ़े"),
    (r"\bसाडे\b",   "साढ़े"),
    (r"\bसाड़े\b",  "साढ़े"),
    # डेढ़ variants
    (r"\bडेड\b",    "डेढ़"),
    (r"\bडेढ\b",    "डेढ़"),
    (r"\bदेड\b",    "डेढ़"),
    # ढाई variants
    (r"\bढाय\b",    "ढाई"),
    (r"\bधाई\b",    "ढाई"),
    (r"\bडाई\b",    "ढाई"),
    # पाँच / पांच
    (r"\bपांच\b",   "पाँच"),
    (r"\bपाच\b",    "पाँच"),
    (r"\bपाँच\b",   "पाँच"),
    # छह variants
    (r"\bछे\b",     "छह"),
    (r"\bछः\b",     "छह"),
    (r"\bछ\b",      "छह"),
    # ग्यारह
    (r"\bग्यार\b",  "ग्यारह"),
    (r"\bगयारह\b",  "ग्यारह"),
    # बारह
    (r"\bबारा\b",   "बारह"),
    # तेरह
    (r"\bतेरा\b",   "तेरह"),
    # चौदह
    (r"\bचौदा\b",   "चौदह"),
    # पंद्रह
    (r"\bपन्द्रह\b","पंद्रह"),
    (r"\bपद्रह\b",  "पंद्रह"),
    (r"\bपन्दरह\b", "पंद्रह"),
    # सोलह
    (r"\bसोला\b",   "सोलह"),
    # सत्रह
    (r"\bसत्रा\b",  "सत्रह"),
    # अठारह
    (r"\bअठारा\b",  "अठारह"),
    # उन्नीस
    (r"\bउन्नीश\b", "उन्नीस"),
    # बीस
    (r"\bबीश\b",    "बीस"),
    # पचास
    (r"\bपचाश\b",   "पचास"),
    # साठ
    (r"\bसाठ\b",    "साठ"),
    # सत्तर
    (r"\bसत्तर\b",  "सत्तर"),
    # अस्सी
    (r"\bअस्सी\b",  "अस्सी"),
    # नब्बे
    (r"\bनब्बे\b",  "नब्बे"),
    # सौ
    (r"\bशौ\b",     "सौ"),

    # ── Soil types ────────────────────────────────────────────────────────────
    # बलुई  – very commonly mispronounced / mis-spelled
    (r"\bबलई\b",    "बलुई"),
    (r"\bबलुइ\b",   "बलुई"),
    (r"\bबालुई\b",  "बलुई"),
    (r"\bबालु\b",   "बलुई"),
    (r"\bबल हुई\b",   "बलुई"),
    # Note: बलु must NOT be converted since बलुई already contains it;
    # handle via longer match priority in extraction
    (r"\bबलूई\b",   "बलुई"),
    # दोमट
    (r"\bदोमठ\b",   "दोमट"),
    (r"\bदोमत\b",   "दोमट"),
    (r"\bदोमट\b",   "दोमट"),
    # चिकनी
    (r"\bचिकनि\b",  "चिकनी"),
    (r"\bचिकना\b",  "चिकनी"),
    # काली
    (r"\bकाली\b",   "काली"),
    (r"\bकाल\b",    "काली"),
    # लाल
    (r"\bलाल\b",    "लाल"),   # already correct; kept for completeness

    # ── Irrigation ────────────────────────────────────────────────────────────
    # बोरवेल
    (r"\bबोरवेल\b",     "बोरवेल"),
    (r"\bबोरवेला\b",    "बोरवेल"),
    (r"\bबोरवेय\b",     "बोरवेल"),
    (r"\bबोरवेव\b",     "बोरवेल"),
    # स्प्रिंकलर
    (r"\bस्प्रिंकलार\b","स्प्रिंकलर"),
    (r"\bस्प्रिंकर\b",  "स्प्रिंकलर"),
    (r"\bस्परिंकलर\b",  "स्प्रिंकलर"),
    # ड्रिप
    (r"\bड्रिब\b",  "ड्रिप"),
    (r"\bड्रिफ\b",  "ड्रिप"),

    # ── Crop names ────────────────────────────────────────────────────────────
    # गेहूं
    (r"\bगेहु\b",   "गेहूं"),
    (r"\bगेहुं\b",  "गेहूं"),
    (r"\bगेहून\b",  "गेहूं"),
    # सरसों
    (r"\bसरसो\b",   "सरसों"),
    (r"\bसरसन\b",   "सरसों"),
    # मूंग
    (r"\bमूंग\b",   "मूंग"),
    (r"\bमुंग\b",   "मूंग"),
    (r"\bमुग\b",    "मूंग"),
    # सोयाबीन
    (r"\bसोयबीन\b", "सोयाबीन"),
    (r"\bसोयाबिन\b","सोयाबीन"),
    # टमाटर
    (r"\bटमाटर\b",  "टमाटर"),
    (r"\bटमाटा\b",  "टमाटर"),

    # ── Units (Romanised / ASR mistakes) ─────────────────────────────────────
    (r"\beckad\b",   "एकड़"),
    (r"\beckar\b",   "एकड़"),
    (r"\beckd\b",    "एकड़"),
    (r"\becad\b",    "एकड़"),
    (r"\bbigha\b",   "बीघा"),
    (r"\bbeegh\b",   "बीघा"),
    (r"\bhectare\b", "हेक्टेयर"),
    (r"\bhektar\b",  "हेक्टेयर"),
    #BUDGET
    (r"\काम\b",  "कम"),
]

# Compile once — strip \b anchors and handle word boundaries via padding
def _compile_rules(rules):
    compiled = []
    for pattern, replacement in rules:
        # Replace \b with a whitespace boundary that works for Devanagari
        p = pattern.replace(r"\b", r"(?:(?<=\s)|(?<=^)|(?=\s)|(?=$))")
        compiled.append((re.compile(p, re.IGNORECASE | re.UNICODE | re.MULTILINE), replacement))
    return compiled

_COMPILED_RULES = _compile_rules(_NORMALISE_RULES)


def normalise_asr_text(text: str) -> str:
    """
    Apply phonetic / spelling-error normalisation rules to raw ASR output.
    Call this BEFORE any keyword extraction.
    """
    for pattern, replacement in _COMPILED_RULES:
        text = pattern.sub(replacement, text)
    return text


# ─────────────────────────────────────────────────────────────────────────────
# HINDI NUMBER WORD → VALUE  (comprehensive)
# ─────────────────────────────────────────────────────────────────────────────

# Simple units 1-19
_UNITS = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5,
    "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15,
    "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19,
}

# Tens
_TENS = {
    "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50,
    "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
}

# Compound 21-99 (इक्कीस…निन्यानवे) – generated programmatically
_COMPOUND_TENS = {
    20: ("बीस", ["इक्कीस","बाईस","तेईस","चौबीस","पच्चीस",
                 "छब्बीस","सत्ताईस","अट्ठाईस","उनतीस"]),
    30: ("तीस", ["इकतीस","बत्तीस","तेंतीस","चौंतीस","पैंतीस",
                 "छत्तीस","सैंतीस","अड़तीस","उनचालीस"]),
    40: ("चालीस", ["इकतालीस","बयालीस","तैंतालीस","चवालीस","पैंतालीस",
                   "छियालीस","सैंतालीस","अड़तालीस","उनचास"]),
    50: ("पचास", ["इक्यावन","बावन","तिरपन","चौवन","पचपन",
                  "छप्पन","सत्तावन","अट्ठावन","उनसठ"]),
    60: ("साठ",  ["इकसठ","बासठ","तिरसठ","चौंसठ","पैंसठ",
                  "छियासठ","सड़सठ","अड़सठ","उनहत्तर"]),
    70: ("सत्तर",["इकहत्तर","बहत्तर","तिहत्तर","चौहत्तर","पचहत्तर",
                  "छिहत्तर","सतहत्तर","अठहत्तर","उन्नासी"]),
    80: ("अस्सी",["इक्यासी","बयासी","तिरासी","चौरासी","पचासी",
                  "छियासी","सत्तासी","अट्ठासी","नवासी"]),
    90: ("नब्बे",["इक्यानवे","बानवे","तिरानवे","चौरानवे","पचानवे",
                  "छियानवे","सत्तानवे","अट्ठानवे","निन्यानवे"]),
}

# Build full flat lookup
HINDI_NUMBERS: dict = {}
HINDI_NUMBERS.update(_UNITS)
HINDI_NUMBERS.update(_TENS)
HINDI_NUMBERS["सौ"] = 100
HINDI_NUMBERS["दो सौ"] = 200
HINDI_NUMBERS["पाँच सौ"] = 500
HINDI_NUMBERS["हज़ार"] = 1000

for base_val, (_base_word, compounds) in _COMPOUND_TENS.items():
    for i, word in enumerate(compounds):
        HINDI_NUMBERS[word] = base_val + i + 1

# Special fractional values
_FRACTIONAL_NUMBERS = {
    "डेढ़": 1.5,
    "ढाई": 2.5,
    "साढ़े एक": 1.5,
    "साढ़े दो": 2.5,
    "साढ़े तीन": 3.5,
    "साढ़े चार": 4.5,
    "साढ़े पाँच": 5.5,
    "साढ़े सात": 7.5,
    "साढ़े दस": 10.5,
}


AREA_UNITS = {
    # एकड़ — all spoken/ASR variants
    "एकड़":   "एकड़",
    "एकर":    "एकड़",   # most common spoken form
    "एकड":    "एकड़",   # missing nuqta
    "एकड़ी":  "एकड़",
    "एकरे":   "एकड़",
    "अकड़":   "एकड़",
    "अकर":    "एकड़",
    "acre":   "एकड़",
    "acres":  "एकड़",
    "ekar":   "एकड़",
    "ekad":   "एकड़",
    "ekkar":  "एकड़",
    "ekr":    "एकड़",
    "akar":   "एकड़",
    # बीघा
    "बीघा":   "बीघा",
    "बिघा":   "बीघा",
    "बीगा":   "बीघा",
    "बीघ":    "बीघा",
    "bigha":  "बीघा",
    "biga":   "बीघा",
    "beegh":  "बीघा",
    "beegha": "बीघा",
    # हेक्टेयर
    "हेक्टेयर": "हेक्टेयर",
    "हेक्टर":   "हेक्टेयर",
    "हेक्टेर":  "हेक्टेयर",
    "hectare":  "हेक्टेयर",
    "hectares": "हेक्टेयर",
    "hektar":   "हेक्टेयर",
    "hector":   "हेक्टेयर",
}


def _parse_hindi_number(text: str) -> Optional[float]:
    """
    Try to extract a numeric value from Hindi number words.
    Handles: simple units, tens, compounds (इक्कीस…), साढ़े X, डेढ़, ढाई,
    and X सौ (hundreds).
    """
    # Check fractional phrases first (longest match first)
    for phrase in sorted(_FRACTIONAL_NUMBERS, key=len, reverse=True):
        if phrase in text:
            return float(_FRACTIONAL_NUMBERS[phrase])

    # साढ़े + number → that_number + 0.5
    sadhe_m = re.search(r"साढ़े\s*(\S+)", text)
    if sadhe_m:
        word = sadhe_m.group(1)
        if word in HINDI_NUMBERS:
            return HINDI_NUMBERS[word] + 0.5

    # X सौ Y  (e.g. "दो सौ पचास" → 250)
    sau_m = re.search(r"(\S+)\s+सौ(?:\s+(\S+))?", text)
    if sau_m:
        hundreds_word = sau_m.group(1)
        remainder_word = sau_m.group(2)
        if hundreds_word in HINDI_NUMBERS:
            val = HINDI_NUMBERS[hundreds_word] * 100
            if remainder_word and remainder_word in HINDI_NUMBERS:
                val += HINDI_NUMBERS[remainder_word]
            return float(val)

    # Longest match wins (so "इक्कीस" beats "एक")
    for word in sorted(HINDI_NUMBERS, key=len, reverse=True):
        # Use space/start/end boundaries for Hindi (no ASCII \b)
        if re.search(r"(?<![^\s])" + re.escape(word) + r"(?![^\s])", text) or word in text.split():
            return float(HINDI_NUMBERS[word])

    return None


def extract_land_size(text: str) -> Tuple[Optional[float], Optional[str]]:
    """
    Return (amount, unit) or (None, None) if not found.
    Applies ASR normalisation first, then tries:
      1. Digit (optionally with decimal)
      2. Hindi number words (comprehensive)
    """
    # Normalise ASR noise / spelling errors first
    text = normalise_asr_text(text)
    text_lower = text.lower()

    # ── 1. Digit match ────────────────────────────────────────────────────────
    digit_match = re.search(r"(\d+(?:[.,]\d+)?)", text_lower)
    if digit_match:
        amount = float(digit_match.group(1).replace(",", "."))
    else:
        amount = None

    # ── 2. Hindi word numbers (only if no digit found) ───────────────────────
    if amount is None:
        amount = _parse_hindi_number(text_lower)

    # ── 3. Unit ───────────────────────────────────────────────────────────────
    unit = None
    # Check longer keys first to avoid "एकड़" matching inside "दो एकड़"
    for key in sorted(AREA_UNITS, key=len, reverse=True):
        if key.lower() in text_lower:
            unit = AREA_UNITS[key]
            break

    return amount, unit


def extract_crop_from_text(text: str) -> Optional[str]:
    """Find which crop the farmer mentioned (with ASR normalisation)."""
    text = normalise_asr_text(text)
    crop_keywords = {
        # गेहूं
        "गेहूं": "गेहूं", "गेहु": "गेहूं", "गेहुं": "गेहूं", "गेहून": "गेहूं",
        "wheat": "गेहूं", "gehun": "गेहूं", "gehu": "गेहूं",
        # धान
        "धान": "धान", "चावल": "धान", "rice": "धान", "paddy": "धान",
        "dhan": "धान", "chawal": "धान",
        # मक्का
        "मक्का": "मक्का", "corn": "मक्का", "maize": "मक्का", "makka": "मक्का",
        "maका": "मक्का",
        # चना
        "चना": "चना", "chickpea": "चना", "gram": "चना", "chana": "चना",
        # सोयाबीन
        "सोयाबीन": "सोयाबीन", "सोयबीन": "सोयाबीन", "सोयाबिन": "सोयाबीन",
        "soybean": "सोयाबीन", "soya": "सोयाबीन",
        # सरसों
        "सरसों": "सरसों", "सरसो": "सरसों", "सरसन": "सरसों",
        "mustard": "सरसों", "sarson": "सरसों",
        # आलू
        "आलू": "आलू", "आलु": "आलू", "potato": "आलू", "aloo": "आलू",
        # टमाटर
        "टमाटर": "टमाटर", "टमाटा": "टमाटर", "tomato": "टमाटर",
        # प्याज
        "प्याज": "प्याज", "प्याज़": "प्याज", "onion": "प्याज", "pyaj": "प्याज",
        # मूंग
        "मूंग": "मूंग", "मुंग": "मूंग", "मुग": "मूंग",
        "moong": "मूंग", "mung": "मूंग",
    }
    text_lower = text.lower()
    for key in sorted(crop_keywords, key=len, reverse=True):
        if key.lower() in text_lower:
            return crop_keywords[key]
    return None


def extract_soil_from_text(text: str) -> Optional[str]:
    """Find which soil type the farmer mentioned (with ASR normalisation)."""
    text = normalise_asr_text(text)

    # Direct match against SOIL_ADVICE keys (longest first to avoid partial matches)
    for key in sorted(SOIL_ADVICE, key=len, reverse=True):
        if key in text:
            return key

    soil_keywords = {
        # दोमट variants
        "दोमट":    "दोमट",
        "दोमत":    "दोमट",
        "दोमठ":    "दोमट",
        "loam":    "दोमट",
        "domat":   "दोमट",
        "doamT":   "दोमट",
        # काली मिट्टी variants
        "काली":    "काली मिट्टी",
        "काल":     "काली मिट्टी",
        "black":   "काली मिट्टी",
        "kali":    "काली मिट्टी",
        # बलुई / बलुई दोमट – many pronunciations
        "बलुई":    "बलुई दोमट",
        "बलई":     "बलुई दोमट",
        "बालुई":   "बलुई दोमट",
        "बालु":    "बलुई दोमट",
        "बलु":     "बलुई दोमट",
        "बलूई":    "बलुई दोमट",
        "sandy":   "बलुई दोमट",
        "balui":   "बलुई दोमट",
        "baluee":  "बलुई दोमट",
        "balooee": "बलुई दोमट",
        "balooyi": "बलुई दोमट",
        "baluyi":  "बलुई दोमट",
        # लाल मिट्टी
        "लाल":     "लाल मिट्टी",
        "red":     "लाल मिट्टी",
        "lal":     "लाल मिट्टी",
        # चिकनी
        "चिकनी":  "चिकनी",
        "चिकनि":  "चिकनी",
        "चिकना":  "चिकनी",
        "clay":    "चिकनी",
        "chikni":  "चिकनी",
        "chikna":  "चिकनी",
        # पथरीली
        "पथरीली":  "पथरीली",
        "पथरिली":  "पथरीली",
        "rocky":   "पथरीली",
        "pathri":  "पथरीली",
    }
    text_lower = text.lower()
    # Longest key first to avoid partial matches
    for key in sorted(soil_keywords, key=len, reverse=True):
        if key.lower() in text_lower:
            return soil_keywords[key]
    return None


def extract_irrigation_from_text(text: str) -> Optional[str]:
    """Find irrigation method the farmer mentioned (with ASR normalisation)."""
    text = normalise_asr_text(text)
    for key in sorted(IRRIGATION_ADVICE, key=len, reverse=True):
        if key in text:
            return key
    irr_keywords = {
        "नहर":       "नहर", "canal":     "नहर", "nahar": "नहर",
        "कुआं":      "कुआं", "well":     "कुआं", "कुएं": "कुआं",
        "कुवां":     "कुआं", "kuaa":     "कुआं", "kuwa": "कुआं",
        "बोरवेल":    "बोरवेल", "borewell":"बोरवेल", "tube well": "बोरवेल",
        "बोरवेला":   "बोरवेल", "borwell": "बोरवेल",
        "तालाब":     "तालाब", "pond":    "तालाब", "talab": "तालाब",
        "बारिश":     "बारिश", "rain":    "बारिश", "barish": "बारिश",
        "वर्षा":     "वर्षा", "varsha":  "वर्षा",
        "ड्रिप":     "ड्रिप", "drip":    "ड्रिप", "ड्रिब": "ड्रिप",
        "स्प्रिंकलर":"स्प्रिंकलर", "sprinkler": "स्प्रिंकलर",
        "स्परिंकलर": "स्प्रिंकलर",
        "नहीं":      "नहीं", "नही":     "नहीं", "नहि": "नहीं",
        "नहीन":      "नहीं",
    }
    text_lower = text.lower()
    for key in sorted(irr_keywords, key=len, reverse=True):
        if key.lower() in text_lower:
            return irr_keywords[key]
    return None


def extract_budget_from_text(text: str) -> Optional[str]:
    """Return 'कम', 'मध्यम', or 'अधिक'."""
    text = normalise_asr_text(text)
    text_lower = text.lower()
    low_words = ["कम", "थोड़ा", "सीमित", "कम बजट", "गरीब",
                 "kam", "thoda", "limited", "low"]
    med_words = ["मध्यम", "ठीक", "सामान्य", "medium", "moderate", "normal", "theek"]
    high_words = ["अधिक", "ज्यादा", "बहुत", "high", "large", "adhik", "jyada"]

    if any(w in text_lower for w in high_words):
        return "अधिक"
    if any(w in text_lower for w in med_words):
        return "मध्यम"
    if any(w in text_lower for w in low_words):
        return "कम"
    return None


# ─────────────────────────────────────────────────────────────────────────────
# CONVERSATION STATE MACHINE
# ─────────────────────────────────────────────────────────────────────────────

class FarmingAdvisor:
    """
    Multi-turn conversational farming advisor.

    States
    ──────
    IDLE            → waiting for farming initiation
    LAND            → collecting land size
    CROP            → collecting desired crop
    SOIL            → collecting soil type
    IRRIGATION      → collecting irrigation method
    BUDGET          → collecting budget level
    ADVICE          → generating and speaking advice
    FOLLOW_UP       → asking if farmer has more questions
    """

    STATES = [
        "IDLE", "LAND", "CROP", "SOIL",
        "IRRIGATION", "BUDGET", "ADVICE", "FOLLOW_UP",
    ]

    # Prompts spoken to the farmer at each step
    PROMPTS = {
        "LAND":       "आपके खेत का कुल कितना रकबा है? जैसे कि दो एकड़, पाँच बीघा या एक हेक्टेयर।",
        "CROP":       "आप इस मौसम में कौन सी फसल उगाना चाहते हैं?",
        "SOIL":       "आपके खेत की मिट्टी कैसी है? जैसे दोमट, काली, बलुई, लाल या चिकनी।",
        "IRRIGATION": "आप सिंचाई किस तरह करते हैं? नहर, कुआं, बोरवेल, तालाब, बारिश, ड्रिप, या स्प्रिंकलर?",
        "BUDGET":     "आपका इस फसल के लिए बजट कैसा है? कम, मध्यम, या अधिक?",
    }

    # Re-ask prompts (when extraction fails)
    REPROMPTS = {
        "LAND":       "मुझे समझ नहीं आया। कृपया रकबा बताएं, जैसे 'दो एकड़' या 'पाँच बीघा'।",
        "CROP":       "कृपया फसल का नाम बताएं, जैसे गेहूं, धान, मक्का, या सोयाबीन।",
        "SOIL":       "कृपया मिट्टी का प्रकार बताएं, जैसे दोमट, काली, बलुई, या लाल।",
        "IRRIGATION": "कृपया सिंचाई का तरीका बताएं, जैसे नहर, कुआं, बोरवेल, या बारिश।",
        "BUDGET":     "कृपया बताएं – बजट कम है, मध्यम है, या अधिक है?",
    }

    MAX_RETRIES = 2          # how many times to re-prompt before skipping
    SESSION_TIMEOUT = 120    # seconds of silence before session resets

    def __init__(
        self,
        speak_fn: Callable[[str], None],
        listen_fn: Optional[Callable[[], str]] = None,
        intent_fn: Optional[Callable] = None,
        nlp_fn: Optional[Callable] = None,
    ):
        """
        Parameters
        ──────────
        speak_fn  : function that speaks a Hindi string (your speak_hindi)
        listen_fn : optional – if provided, the advisor can drive its own
                    listen-loop for each question; otherwise call handle()
                    from your main loop (recommended for Raspberry Pi)
        intent_fn : your hybrid_intent_detection (used for follow-up detection)
        nlp_fn    : your analyze_text / lemma extractor
        """
        self.speak = speak_fn
        self._listen = listen_fn
        self._intent_fn = intent_fn
        self._nlp_fn = nlp_fn

        self._reset_session()

    # ── public ──────────────────────────────────────────────────────────────

    @property
    def session_active(self) -> bool:
        return self._state != "IDLE"

    def handle(self, text: str) -> bool:
        """
        Process one utterance from the farmer.
        Returns True while session is active, False when it ends.
        Call this from your main loop whenever intent == 'farming_advice'
        OR whenever self.session_active is True.
        """
        # Session timeout guard
        if self._state != "IDLE":
            if time.time() - self._last_input_time > self.SESSION_TIMEOUT:
                logger.info("FarmingAdvisor: session timed out")
                self.speak("बहुत देर हो गई। सलाह फिर से शुरू करें।")
                self._reset_session()
                return False

        self._last_input_time = time.time()
        text = text.strip()

        # Allow farmer to exit at any point
        if self._is_exit(text):
            self.speak("ठीक है। खेती की सलाह बंद कर रहा हूँ। अगली बार फिर बात करेंगे।")
            self._reset_session()
            return False

        try:
            return self._dispatch(text)
        except Exception as exc:
            logger.error("FarmingAdvisor error in state %s: %s", self._state, exc, exc_info=True)
            self.speak("माफ़ कीजिए, कुछ गड़बड़ हो गई। कृपया फिर से शुरू करें।")
            self._reset_session()
            return False

    def start_session(self):
        """Call this when the initiation phrase is detected to kick off the flow."""
        self._reset_session()
        self._state = "LAND"
        self._last_input_time = time.time()
        self.speak(
            "नमस्ते किसान भाई! मैं राजू हूँ। "
            "मैं आपको अधिकतम पैदावार और टिकाऊ खेती के लिए सलाह दूंगा। "
            "पहले कुछ जानकारी चाहिए।"
        )
        time.sleep(0.4)
        self.speak(self.PROMPTS["LAND"])

    # ── private ─────────────────────────────────────────────────────────────

    def _reset_session(self):
        self._state = "IDLE"
        self._land_size: Optional[float] = None
        self._land_unit: Optional[str] = None
        self._crop: Optional[str] = None
        self._soil: Optional[str] = None
        self._irrigation: Optional[str] = None
        self._budget: Optional[str] = None
        self._retry_count: int = 0
        self._last_input_time: float = time.time()

    def _is_exit(self, text: str) -> bool:
        exit_tokens = [
            "रुक", "बंद", "बंद करो", "शुक्रिया", "धन्यवाद",
            "बस", "ठीक है", "छोड़ो", "band", "ruk", "shukriya",
        ]
        text_lower = text.lower()
        return any(tok in text_lower for tok in exit_tokens)

    def _dispatch(self, text: str) -> bool:
        """Route text to the correct state handler."""
        if self._state == "IDLE":
            # Should not normally reach here; start_session() should be called first
            self.start_session()
            return True
        elif self._state == "LAND":
            return self._handle_land(text)
        elif self._state == "CROP":
            return self._handle_crop(text)
        elif self._state == "SOIL":
            return self._handle_soil(text)
        elif self._state == "IRRIGATION":
            return self._handle_irrigation(text)
        elif self._state == "BUDGET":
            return self._handle_budget(text)
        elif self._state == "FOLLOW_UP":
            return self._handle_follow_up(text)
        else:
            logger.warning("FarmingAdvisor: unknown state %s", self._state)
            self._reset_session()
            return False

    # ── state handlers ───────────────────────────────────────────────────────

    def _handle_land(self, text: str) -> bool:
        amount, unit = extract_land_size(text)

        if amount is not None:
            self._land_size = amount
            self._land_unit = unit or "एकड़"   # default unit if unspecified
            unit_str = self._land_unit
            self._retry_count = 0
            self.speak(f"ठीक है, {amount} {unit_str}। अब बताइए –")
            time.sleep(0.3)
            self._state = "CROP"
            self.speak(self.PROMPTS["CROP"])
        else:
            self._retry_count += 1
            if self._retry_count <= self.MAX_RETRIES:
                self.speak(self.REPROMPTS["LAND"])
            else:
                # Skip with default and move on
                self._land_size = 1.0
                self._land_unit = "एकड़"
                self._retry_count = 0
                self.speak("कोई बात नहीं, आगे बढ़ते हैं।")
                time.sleep(0.3)
                self._state = "CROP"
                self.speak(self.PROMPTS["CROP"])
        return True

    def _handle_crop(self, text: str) -> bool:
        crop = extract_crop_from_text(text)

        if crop:
            self._crop = crop
            self._retry_count = 0
            self.speak(f"{crop} एक अच्छी फसल है।")
            time.sleep(0.3)
            self._state = "SOIL"
            self.speak(self.PROMPTS["SOIL"])
        else:
            self._retry_count += 1
            if self._retry_count <= self.MAX_RETRIES:
                self.speak(self.REPROMPTS["CROP"])
            else:
                self._crop = None
                self._retry_count = 0
                self.speak("ठीक है, मैं सामान्य सलाह दूंगा।")
                time.sleep(0.3)
                self._state = "SOIL"
                self.speak(self.PROMPTS["SOIL"])
        return True

    def _handle_soil(self, text: str) -> bool:
        soil = extract_soil_from_text(text)

        if soil:
            self._soil = soil
            self._retry_count = 0
            self.speak(f"{soil} मिट्टी नोट हो गई।")
            time.sleep(0.3)
            self._state = "IRRIGATION"
            self.speak(self.PROMPTS["IRRIGATION"])
        else:
            self._retry_count += 1
            if self._retry_count <= self.MAX_RETRIES:
                self.speak(self.REPROMPTS["SOIL"])
            else:
                self._soil = None
                self._retry_count = 0
                self.speak("ठीक है।")
                time.sleep(0.3)
                self._state = "IRRIGATION"
                self.speak(self.PROMPTS["IRRIGATION"])
        return True

    def _handle_irrigation(self, text: str) -> bool:
        irrigation = extract_irrigation_from_text(text)

        if irrigation:
            self._irrigation = irrigation
            self._retry_count = 0
            time.sleep(0.2)
            self._state = "BUDGET"
            self.speak(self.PROMPTS["BUDGET"])
        else:
            self._retry_count += 1
            if self._retry_count <= self.MAX_RETRIES:
                self.speak(self.REPROMPTS["IRRIGATION"])
            else:
                self._irrigation = None
                self._retry_count = 0
                self.speak("ठीक है।")
                time.sleep(0.2)
                self._state = "BUDGET"
                self.speak(self.PROMPTS["BUDGET"])
        return True

    def _handle_budget(self, text: str) -> bool:
        budget = extract_budget_from_text(text)

        if budget:
            self._budget = budget
            self._retry_count = 0
            self.speak(f"समझ गया। अब मैं आपकी पूरी सलाह तैयार कर रहा हूँ।")
            time.sleep(0.5)
            self._state = "ADVICE"
            self._deliver_advice()
        else:
            self._retry_count += 1
            if self._retry_count <= self.MAX_RETRIES:
                self.speak(self.REPROMPTS["BUDGET"])
            else:
                self._budget = "मध्यम"   # safe default
                self._retry_count = 0
                self.speak("मैं मध्यम बजट मानकर सलाह देता हूँ।")
                time.sleep(0.4)
                self._state = "ADVICE"
                self._deliver_advice()
        return True

    def _deliver_advice(self):
        """Generate and speak the complete personalised strategy."""
        advice_lines = self._build_advice()
        for line in advice_lines:
            if line.strip():
                self.speak(line)
                time.sleep(0.4)   # natural pause between sentences

        # Move to follow-up
        time.sleep(0.5)
        self._state = "FOLLOW_UP"
        self.speak("क्या आप कोई और जानकारी चाहते हैं? हाँ या नहीं बोलें।")

    def _build_advice(self):
        """Return a list of Hindi sentences forming the complete strategy."""
        lines = []

        # ── Header ──────────────────────────────────────────────────────────
        land_str = (
            f"{self._land_size} {self._land_unit}" if self._land_size else "आपके खेत"
        )
        crop_str = self._crop or "आपकी फसल"
        lines.append(
            f"ठीक है। {land_str} में {crop_str} के लिए यह रही आपकी पूरी सलाह।"
        )

        # ── Soil advice ──────────────────────────────────────────────────────
        if self._soil and self._soil in SOIL_ADVICE:
            lines.append(f"मिट्टी: {SOIL_ADVICE[self._soil]}")
        elif self._soil:
            lines.append(f"{self._soil} मिट्टी के लिए जैविक खाद डालते रहें।")

        # ── Crop-specific advice ─────────────────────────────────────────────
        if self._crop and self._crop in CROP_ADVICE:
            ca = CROP_ADVICE[self._crop]

            # Soil compatibility warning
            if self._soil and ca["soil"] and self._soil not in ca["soil"]:
                preferred = " या ".join(ca["soil"])
                lines.append(
                    f"ध्यान दें: {self._crop} के लिए {preferred} मिट्टी बेहतर होती है।"
                )

            # Yield tip
            lines.append(f"उपज बढ़ाने के लिए: {ca['yield_tip']}")

            # Intercropping
            lines.append(
                f"साथ में {ca['intercrop']} लगाएं – इससे अतिरिक्त आय और कीट नियंत्रण होगा।"
            )

            # Crop rotation
            lines.append(f"फसल चक्र अपनाएं: {ca['rotation']}।")

            # Organic tip
            lines.append(f"जैविक उपाय: {ca['organic_tip']}")

            # Sustainability tip specific to crop
            lines.append(f"दीर्घकालिक टिकाऊपन: {ca['sustainability']}")

        else:
            # Generic advice when crop unknown
            lines.append(
                "उन्नत किस्म के बीज, संतुलित खाद, और समय पर सिंचाई तीनों जरूरी हैं।"
            )

        # ── Irrigation advice ────────────────────────────────────────────────
        if self._irrigation and self._irrigation in IRRIGATION_ADVICE:
            lines.append(f"सिंचाई सुझाव: {IRRIGATION_ADVICE[self._irrigation]}")

        # ── Budget advice ────────────────────────────────────────────────────
        if self._budget and self._budget in BUDGET_ADVICE:
            lines.append(f"बजट प्रबंधन: {BUDGET_ADVICE[self._budget]}")

        # ── Area-specific tip ────────────────────────────────────────────────
        if self._land_size is not None:
            if self._land_size <= 2:
                lines.append(
                    "छोटे खेत में सब्जी या फल उगाना अधिक लाभदायक हो सकता है।"
                )
            elif self._land_size >= 10:
                lines.append(
                    "बड़े खेत में यंत्रीकृत खेती और सामूहिक विपणन से लागत कम होगी।"
                )

        # ── Universal sustainability tips ────────────────────────────────────
        lines.append("अब कुछ सामान्य टिकाऊ खेती के सुझाव:")
        for tip in SUSTAINABILITY_TIPS[:3]:   # speak top 3 to keep it concise
            lines.append(tip)

        # ── Closing ──────────────────────────────────────────────────────────
        lines.append(
            "इन सुझावों को अपनाकर आप अपनी फसल और आय दोनों बढ़ा सकते हैं।"
        )

        return lines

    def _handle_follow_up(self, text: str) -> bool:
        """After advice is given, ask if farmer wants more."""
        text_lower = text.lower()

        yes_tokens = [
            "हाँ", "हां", "हा", "ठीक है", "बताओ", "और", "हाँ जी", "बोलो",
            "ha", "haan", "yes", "aur", "batao",
        ]
        no_tokens = [
            "नहीं", "नही", "बस", "ठीक", "शुक्रिया", "धन्यवाद", "बंद",
            "no", "nahi", "bas", "shukriya", "band",
        ]

        if any(tok in text_lower for tok in yes_tokens):
            # Restart from crop step for a different crop/question
            self.speak(
                "ज़रूर। आप किस और विषय पर जानना चाहते हैं? "
                "कोई नई फसल, मिट्टी, या कोई और सवाल पूछें।"
            )
            self._state = "CROP"
            self._crop = None
            self._soil = None
            self._irrigation = None
            self._budget = None
            self._retry_count = 0
            return True
        elif any(tok in text_lower for tok in no_tokens):
            self.speak(
                "बहुत अच्छा। आपकी खेती हमेशा समृद्ध रहे। "
                "फिर कभी जरूरत हो तो 'राजू खेती सलाह' कहें।"
            )
            self._reset_session()
            return False
        else:
            # Treat unrecognised input as a follow-up question about a crop/topic
            crop = extract_crop_from_text(text)
            if crop:
                self._crop = crop
                self._soil = None
                self._irrigation = None
                self._budget = None
                self._retry_count = 0
                self.speak(f"{crop} के बारे में जानना चाहते हैं। बताइए –")
                time.sleep(0.3)
                self._state = "SOIL"
                self.speak(self.PROMPTS["SOIL"])
                return True
            # Neither yes/no/crop – re-prompt
            self.speak("कृपया 'हाँ' या 'नहीं' बोलें।")
            return True


# ─────────────────────────────────────────────────────────────────────────────
# LISTEN HELPER  (wire up to your Vosk stream in code6.py)
# ─────────────────────────────────────────────────────────────────────────────

def make_listen_fn(vosk_stream, recognizer, normalizer_obj, timeout: float = 8.0):
    """
    Factory returns a listen_one_utterance() closure that uses your
    existing Vosk stream.  Pass to FarmingAdvisor as listen_fn.

    Usage in code6.py
    ─────────────────
        from farming_advisor import make_listen_fn, FarmingAdvisor

        listen_one = make_listen_fn(stream, rec, normalizer)
        advisor = FarmingAdvisor(
            speak_fn=speak_hindi,
            listen_fn=listen_one,
            intent_fn=hybrid_intent_detection,
        )
    """
    import json as _json

    def listen_one_utterance() -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data = vosk_stream.read(4000, exception_on_overflow=False)
            except OSError as exc:
                logger.error("Audio stream read error: %s", exc)
                return ""
            if recognizer.AcceptWaveform(data):
                result = _json.loads(recognizer.Result())
                text = result.get("text", "").strip()
                if text:
                    text = normalizer_obj.normalize(text)
                    print(f"👤 Farmer: {text}")
                    return text
        return ""   # timeout → empty string

    return listen_one_utterance


