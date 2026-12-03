"""Auto-tagging of posts by Andhra Pradesh district / topic keywords (English + Telugu)."""
import re

# slug -> (display name, Telugu name, [keywords, case-insensitive substring match])
DISTRICTS = {
    "srikakulam": ("Srikakulam", "శ్రీకాకుళం", ["srikakulam", "శ్రీకాకుళం"]),
    "vizianagaram": ("Vizianagaram", "విజయనగరం", ["vizianagaram", "విజయనగరం", "bhogapuram", "భోగాపురం"]),
    "parvathipuram-manyam": ("Parvathipuram Manyam", "పార్వతీపురం మన్యం", ["parvathipuram", "పార్వతీపురం"]),
    "visakhapatnam": ("Visakhapatnam", "విశాఖపట్నం", ["visakhapatnam", "vizag", "visakha", "విశాఖ"]),
    "alluri-sitarama-raju": ("Alluri Sitarama Raju", "అల్లూరి సీతారామరాజు", ["alluri", "అల్లూరి", "paderu", "పాడేరు"]),
    "anakapalli": ("Anakapalli", "అనకాపల్లి", ["anakapalli", "anakapalle", "అనకాపల్లి"]),
    "kakinada": ("Kakinada", "కాకినాడ", ["kakinada", "కాకినాడ"]),
    "east-godavari": ("East Godavari", "తూర్పు గోదావరి", ["east godavari", "తూర్పు గోదావరి", "rajahmundry", "రాజమహేంద్రవరం", "రాజమండ్రి"]),
    "konaseema": ("Konaseema", "కోనసీమ", ["konaseema", "కోనసీమ", "amalapuram", "అమలాపురం"]),
    "west-godavari": ("West Godavari", "పశ్చిమ గోదావరి", ["west godavari", "పశ్చిమ గోదావరి", "bhimavaram", "భీమవరం"]),
    "eluru": ("Eluru", "ఏలూరు", ["eluru", "ఏలూరు"]),
    "krishna": ("Krishna", "కృష్ణా", ["krishna district", "కృష్ణా జిల్లా", "machilipatnam", "మచిలీపట్నం"]),
    "ntr-vijayawada": ("NTR District / Vijayawada", "ఎన్టీఆర్ జిల్లా / విజయవాడ", ["vijayawada", "విజయవాడ", "ntr district", "ఎన్టీఆర్ జిల్లా"]),
    "guntur": ("Guntur", "గుంటూరు", ["guntur", "గుంటూరు", "mangalagiri", "మంగళగిరి", "tadepalli", "తాడేపల్లి"]),
    "palnadu": ("Palnadu", "పల్నాడు", ["palnadu", "పల్నాడు", "narasaraopet", "నరసరావుపేట"]),
    "bapatla": ("Bapatla", "బాపట్ల", ["bapatla", "బాపట్ల"]),
    "prakasam": ("Prakasam", "ప్రకాశం", ["prakasam", "ప్రకాశం", "ongole", "ఒంగోలు", "donakonda", "దొనకొండ"]),
    "nellore": ("Nellore", "నెల్లూరు", ["nellore", "నెల్లూరు"]),
    "kurnool": ("Kurnool", "కర్నూలు", ["kurnool", "కర్నూలు", "కర్నూల్"]),
    "nandyal": ("Nandyal", "నంద్యాల", ["nandyal", "నంద్యాల"]),
    "anantapur": ("Anantapur", "అనంతపురం", ["anantapur", "anantapuram", "అనంతపురం"]),
    "sri-sathya-sai": ("Sri Sathya Sai", "శ్రీ సత్యసాయి", ["sathya sai", "puttaparthi", "సత్యసాయి", "పుట్టపర్తి", "hindupur", "హిందూపురం"]),
    "kadapa": ("YSR Kadapa", "వైఎస్సార్ కడప", ["kadapa", "cuddapah", "కడప", "pulivendula", "పులివెందుల", "వైఎస్సార్ జిల్లా"]),
    "annamayya": ("Annamayya", "అన్నమయ్య", ["annamayya", "అన్నమయ్య", "rayachoti", "రాయచోటి"]),
    "tirupati": ("Tirupati", "తిరుపతి", ["tirupati", "tirumala", "తిరుపతి", "తిరుమల", "ttd"]),
    "chittoor": ("Chittoor", "చిత్తూరు", ["chittoor", "చిత్తూరు", "kuppam", "కుప్పం", "nagari", "నగరి"]),
}

# slug -> (display name, Telugu name, keywords)
TOPICS = {
    "ysrcp": ("YSRCP", "వైఎస్సార్‌సీపీ", ["ysrcp", "ysr congress", "వైఎస్సార్‌సీపీ", "వైఎస్సార్సీపీ", "వైసీపీ", "ys jagan", "jagan", "జగన్"]),
    "tdp": ("TDP", "టీడీపీ", ["tdp", "టీడీపీ", "telugu desam", "తెలుగుదేశం", "chandrababu", "చంద్రబాబు", "nara lokesh", "లోకేశ్", "లోకేష్"]),
    "jana-sena": ("Jana Sena", "జనసేన", ["jana sena", "janasena", "జనసేన", "pawan kalyan", "పవన్ కల్యాణ్", "పవన్ కళ్యాణ్"]),
    "bjp": ("BJP", "బీజేపీ", ["bjp", "బీజేపీ", "bharatiya janata"]),
    "elections": ("Elections", "ఎన్నికలు", ["election", "sarpanch", "mptc", "zptc", "polling", "counting", "ఎన్నిక", "సర్పంచ్", "ఓట్ల", "ఓటర్", "కౌంటింగ్", "పోలింగ్", "ఎంపీటీసీ"]),
    "crime": ("Crime & Law and Order", "నేరాలు", ["police", "arrest", "murder", "attack", "assault", "crime", "పోలీసు", "అరెస్ట్", "హత్య", "దాడి", "దాష్టీకం"]),
    "farmers": ("Farmers & Agriculture", "రైతులు", ["farmer", "crop", "agricultur", "paddy", "రైతు", "పంట", "ధాన్యం"]),
    "amaravati": ("Amaravati & CRDA", "అమరావతి", ["amaravati", "amaravathi", "crda", "అమరావతి"]),
    "welfare": ("Welfare Schemes", "సంక్షేమం", ["welfare", "scheme", "pension", "సంక్షేమ", "పథకం", "పథకాలు", "పింఛన్"]),
    "health": ("Health", "ఆరోగ్యం", ["health", "hospital", "ambulance", "aarogyasri", "ఆరోగ్య", "ఆస్పత్రి", "ఆసుపత్రి", "అంబులెన్స్"]),
    "education-jobs": ("Education & Jobs", "విద్య, ఉద్యోగాలు", ["education", "school", "student", "dsc", "teacher", "jobs", "recruitment", "విద్య", "పాఠశాల", "విద్యార్థి", "ఉద్యోగ", "ఉపాధ్యాయ"]),
    "liquor": ("Liquor Policy", "మద్యం విధానం", ["liquor", "liquior", "alcohol", "మద్యం", "సారా"]),
    "power-energy": ("Power & Energy", "విద్యుత్", ["electricity", "power tariff", "apercl", "apserc", "discom", "విద్యుత్", "కరెంట్"]),
    "industry-investment": ("Industry & Investment", "పరిశ్రమలు", ["industr", "investment", "manufactur", "పరిశ్రమ", "పెట్టుబడ"]),
    "courts": ("Courts & Legal", "న్యాయస్థానాలు", ["high court", "supreme court", "court", "hc order", "హైకోర్టు", "సుప్రీంకోర్టు", "కోర్టు"]),
    "delimitation": ("Delimitation", "డీలిమిటేషన్", ["delimitation", "డీలిమిటేషన్"]),
}


_cache = {}


def _match(kw, low):
    if not kw.isascii():
        return kw in low
    rx = _cache.get(kw)
    if rx is None:
        rx = re.compile(r"(?<![a-z0-9])" + re.escape(kw) + (r"(?![a-z0-9])" if len(kw) <= 4 else ""))
        _cache[kw] = rx
    return bool(rx.search(low))


def tag_post(text):
    low = text.lower()
    dists = [s for s, (_, _, kws) in DISTRICTS.items() if any(_match(k, low) for k in kws)]
    tops = [s for s, (_, _, kws) in TOPICS.items() if any(_match(k, low) for k in kws)]
    return dists, tops
