"""Names that only a signed-in admin may use, and names that look like them. Standard library only: the message board uses it too."""
import re
import unicodedata

INSIDE = ("admin", "operator", "moderator", "superuser", "webmaster", "official", "manager", "sysop", "survivalkit")      # Refused anywhere in a name
WHOLE = ("root", "owner", "system", "staff", "support", "mod", "kit", "host", "server", "security")                       # Common in real names, so only alone or beside "kit"
FINE = ("badminton", "cooperator")
DIGITS = str.maketrans("0134567892@$!|+", "oieasgtbgzasiit")
SOUND = dict(zip("абвгдезийклмнопрстуфіїє" "αβγδεικλμνοπρστ", "abvgdezijklmnoprstufiie" "abgdeiklmnoprst"))
LOOK = dict(zip("авеіїјкмнорсԁтухѕпгԛԝһлո" "αβεικνορτυχωηꓮꓓꓟꓲꓠꓳꓑꓰꓣꓔꓢ", "abeiijkmhopcdtyxsnrqwhnn" "abeikvoptuxwnadminoperts"))


def script(letter):
    return unicodedata.name(letter, "?").split(" ")[0]


def folded(name, other):
    """Plain letters a to z: no accents, fancy fonts, digits for letters, signs or doubled letters. i, l, 1 and y count as one letter."""
    out = []
    for c in unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", name).casefold()):
        if not c.isascii():
            found = re.search(r"(?:LATIN|INDICATOR SYMBOL).* LETTER (?:SMALL CAPITAL |DOTLESS |SCRIPT |OPEN |TURNED )?([A-Z])(?= |$)", unicodedata.name(c, ""))
            c = other.get(c) or (found[1].lower() if found else "")
        out.append(c)
    text = re.sub("[^a-z]", "", "".join(out).translate(DIGITS)).replace("l", "i").replace("y", "i").replace("j", "i")
    return re.sub(r"(.)\1+", r"\1", text)


def close(a, b):
    """The same but for two swapped letters or, in long words, one wrong, missing or extra letter."""
    if len(a) == len(b):
        off = [i for i in range(len(a)) if a[i] != b[i]]
        return len(off) == 2 and off[1] == off[0] + 1 and a[off[0]] == b[off[1]] and a[off[1]] == b[off[0]] or len(off) == 1 and len(b) > 7
    short, long = sorted((a, b), key=len)
    return len(b) > 7 and len(long) - len(short) == 1 and any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def reserved(name, own=()):
    """True if only an admin may use this name. own: the kit's own names."""
    letters = [c for c in unicodedata.normalize("NFKC", name) if c.isalpha()]
    kinds = {script(c) for c in letters}
    if "LATIN" in kinds and kinds & {"CYRILLIC", "GREEK", "COPTIC", "ARMENIAN", "CHEROKEE", "LISU"}:       # Nobody's name mixes these alphabets, except to fool people
        return True
    plain = lambda text: folded(text, {})
    inside, whole, kit = [plain(w) for w in INSIDE], {plain(w) for w in WHOLE}, plain("kit")
    for other in (SOUND, LOOK):
        for swap in (lambda t: t, lambda t: t.replace("rn", "m"), lambda t: t.replace("ci", "d"), lambda t: t.replace("rn", "m").replace("ci", "d"), lambda t: t.replace("nn", "m")):
            text = re.sub(r"(.)\1+", r"\1", swap(folded(name, other)))
            if text and text in {plain(n) for n in own}:
                return True
            for word in FINE:
                text = text.replace(plain(word), "")
            if any(w in text for w in inside):
                return True
            core = re.sub(f"^(the)?({kit})?|({kit})$", "", text)
            if text in whole or core in whole or text in ("thekit", "thekit".replace("l", "i")):
                return True
            words = [re.sub(r"(.)\1+", r"\1", swap(folded(w, other))) for w in re.split(r"[\W_]+", name)] + [text]
            if any(close(w, r) for w in words if w and w not in map(plain, FINE) for r in inside + [plain("administrator")]):
                return True
    return False
