"""Hindi (Devanagari) support for claim documents.

OCR returns Devanagari text. We translate the *labels and known charge names* to the English vocabulary that the
deterministic parser understands, and transliterate names only to compare or report them in the core system's Latin
script. The original text is always kept as the evidence excerpt.
"""

import re

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Longest phrases first: "भर्ती की तिथि" must win over "तिथि".
PHRASES = {
    "अंतिम बिल": "FINAL BILL",
    "डिस्चार्ज सारांश": "DISCHARGE SUMMARY",
    "छुट्टी का सारांश": "DISCHARGE SUMMARY",
    "छुट्टी सारांश": "DISCHARGE SUMMARY",
    "बिल संख्या": "Bill No",
    "बिल नंबर": "Bill No",
    "बिल क्रमांक": "Bill No",
    "बिल दिनांक": "Bill Date",
    "मरीज का नाम": "Patient",
    "मरीज़ का नाम": "Patient",
    "रोगी का नाम": "Patient",
    "पॉलिसी संख्या": "Policy No",
    "पॉलिसी नंबर": "Policy No",
    "भर्ती की तारीख": "Date of admission",
    "भर्ती की तिथि": "Date of admission",
    "भर्ती दिनांक": "Date of admission",
    "भर्ती तिथि": "Date of admission",
    "छुट्टी की तारीख": "Date of discharge",
    "छुट्टी की तिथि": "Date of discharge",
    "छुट्टी दिनांक": "Date of discharge",
    "डिस्चार्ज की तारीख": "Date of discharge",
    "डिस्चार्ज की तिथि": "Date of discharge",
    "डिस्चार्ज दिनांक": "Date of discharge",
    "कमरे का किराया": "Room rent",
    "कमरा किराया": "Room rent",
    "नर्सिंग शुल्क": "Nursing charges",
    "डॉक्टर शुल्क": "Doctor visit charges",
    "डॉक्टर विजिट शुल्क": "Doctor visit charges",
    "सर्जन शुल्क": "Surgeon fees",
    "एनेस्थीसिया शुल्क": "Anaesthetist fees",
    "ऑपरेशन थिएटर शुल्क": "OT charges",
    "ओटी शुल्क": "OT charges",
    "परिचारक शुल्क": "Attendant charges",
    "दस्तावेज शुल्क": "Documentation charges",
    "टेलीफोन शुल्क": "Telephone charges",
    "भर्ती किट": "Admission kit",
    "प्रसाधन सामग्री": "Toiletries",
    "उपभोग्य सामग्री": "Consumables",
    "कुल राशि": "TOTAL",
    "कुल योग": "TOTAL",
    "दवाइयाँ": "Pharmacy",
    "दवाइयां": "Pharmacy",
    "दवाएं": "Pharmacy",
    "दवा शुल्क": "Pharmacy",
    "इम्प्लांट": "Implants",
    "दस्ताने": "Gloves",
    "जांच शुल्क": "Diagnostics",
    "जाँच शुल्क": "Diagnostics",
    "जांच": "Diagnostics",
    "जाँच": "Diagnostics",
    "विवरण": "Particulars",
    "निदान": "Diagnosis",
    "आयु": "Age",
    "उम्र": "Age",
    "लिंग": "Sex",
    "नाम": "Name",
    "मरीज़": "Patient",
    "मरीज": "Patient",
    "रोगी": "Patient",
    "कमरा": "Room",
    "प्रति दिन": "/day",
    "प्रतिदिन": "/day",
    "रुपये": "Rs",
    "रु.": "Rs",
    "रु": "Rs",
    "वर्ष": "years",
    "साल": "years",
    "कुल": "TOTAL",
    "पुरुष": "M",
    "महिला": "F",
    "दवा पर्ची": "Prescription",
    "पर्चा": "Prescription",
    "गोली": "Tab",
    # Diagnoses that occur in the policy rules or are common on Indian discharge summaries.
    "मोतियाबिंद": "Cataract",
    "डेंगू बुखार": "Dengue fever",
    "डेंगू": "Dengue fever",
    "निमोनिया": "Pneumonia",
    "न्यूमोनिया": "Pneumonia",
    "टाइफाइड बुखार": "Typhoid fever",
    "टाइफाइड": "Typhoid fever",
    "अपेंडिसाइटिस": "Acute appendicitis",
    "वंक्षण हर्निया": "Inguinal hernia",
    "घुटना प्रत्यारोपण": "Knee replacement",
    "गुर्दे की पथरी": "Kidney stones",
    "किडनी की पथरी": "Kidney stones",
    "गुर्दे में पथरी": "Kidney stones",
    "किडनी में पथरी": "Kidney stones",
    "घुटने का प्रत्यारोपण": "Knee replacement",
    "इनगुइनल हर्निया": "Inguinal hernia",
    "हिस्टेरेक्टॉमी": "Hysterectomy",
}
# Only complete words are translated, so a label can never be cut out of the middle of a name.
_EDGE = r"[\u0900-\u0963\u0970-\u097F]"
_PATTERN = re.compile(rf"(?<!{_EDGE})(" + "|".join(re.escape(key) for key in sorted(PHRASES, key=len, reverse=True)) + rf")(?!{_EDGE})")


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


def translate_labels(text: str) -> str:
    if not has_devanagari(text):
        return text
    return _PATTERN.sub(lambda match: PHRASES[match.group(1)], text.translate(DIGITS).replace("।", "."))


CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h", "ळ": "l",
}  # fmt: skip
VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}  # fmt: skip
SIGNS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e"}
VIRAMA = "्"


def _word(word: str) -> str:
    output = ""
    index = 0
    while index < len(word):
        char = word[index]
        following = word[index + 1] if index + 1 < len(word) else ""
        if following == "़":  # nukta
            char = {"ज": "ज", "फ": "फ"}.get(char, char)
            index += 1
            following = word[index + 1] if index + 1 < len(word) else ""
        if char in CONSONANTS:
            output += CONSONANTS[char]
            if following in SIGNS:
                output += SIGNS[following]
                index += 1
            elif following == VIRAMA:
                index += 1
            elif following:  # inherent vowel, silent at the end of a word
                output += "a"
        elif char in VOWELS:
            output += VOWELS[char]
        elif char in "ंँ":
            output += "n"
        elif char.isascii():
            output += char
        index += 1
    return output


def transliterate(text: str) -> str:
    """Readable Latin form of a Devanagari name, e.g. 'गीता सक्सेना' -> 'Gita Saksena'."""
    if not has_devanagari(text):
        return text
    return " ".join(_word(word).capitalize() for word in text.split())


def phonetic(name: str) -> str:
    """Fold spelling choices that differ between Hindi transliteration and common English spellings."""
    value = re.sub(r"[^a-z]", "", name.lower())
    for source, target in (("ksh", "x"), ("ks", "x"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("aa", "a"), ("ph", "f"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("w", "v"), ("y", "i"), ("q", "k"), ("c", "k"), ("kh", "k"), ("z", "j")):  # fmt: skip
        value = value.replace(source, target)
    value = re.sub(r"(.)\1+", r"\1", value)
    return value[:1] + re.sub(r"[aeiou]", "", value[1:])
