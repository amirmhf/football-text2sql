from __future__ import annotations

import difflib
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

_ARABIC_TO_PERSIAN = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ئ": "ی",
        "ك": "ک",
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ة": "ه",
        "ؤ": "و",
        "۰": "0",
        "۱": "1",
        "۲": "2",
        "۳": "3",
        "۴": "4",
        "۵": "5",
        "۶": "6",
        "۷": "7",
        "۸": "8",
        "۹": "9",
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
    }
)

_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_ZWNJ_AND_PUNCT_RE = re.compile(r"[\u200c\u200d\u200f\u200e\-_.,،؛:!؟?()\[\]\"']+")
_WHITESPACE_RE = re.compile(r"\s+")

# Common English domain words to ignore during fuzzy Latin-to-Persian person matching
_EN_STOPWORDS = {
    "who", "what", "which", "where", "when", "how", "many", "much", "did", "does",
    "have", "has", "had", "was", "were", "are", "the", "and", "for", "with", "from",
    "this", "that", "season", "league", "table", "team", "teams", "club", "clubs",
    "match", "matches", "game", "games", "fixture", "fixtures", "round", "week",
    "player", "players", "coach", "coaches", "manager", "managers", "referee",
    "referees", "stadium", "stadiums", "goal", "goals", "scorer", "scorers",
    "score", "scored", "assist", "assists", "card", "cards", "yellow", "red",
    "second", "penalty", "penalties", "converted", "awarded", "saved", "missed",
    "clean", "sheet", "sheets", "minute", "minutes", "played", "home", "away",
    "most", "best", "top", "list", "all", "own", "formation", "formations",
    "starting", "starter", "bench", "lineup", "substitution", "var", "decision",
    "decisions", "late", "after", "before", "during", "changed", "change", "fans",
    "delete", "remove", "drop", "update", "insert", "cancelled", "finished",
    "scheduled", "tehran", "derby", "iran", "persian", "gulf", "pro", "record",
    "points", "wins", "win", "draw", "draws", "loss", "losses", "conceded",
    "goalkeeper", "goalkeepers", "defender", "midfielder", "forward", "first",
    "last", "different", "used", "received", "shown", "benefited", "each", "kind",
}

TEAM_EXTRA_ALIASES: dict[int, list[str]] = {
    1: ["ذوب آهن", "ذوب اهن", "zob ahan", "zobahan"],
    2: ["فجر سپاسی", "فجر شهید سپاسی", "فجر", "fajr sepasi", "fajr"],
    4: ["استقلال تهران", "استقلال", "esteghlal"],
    6: ["پرسپولیس تهران", "پرسپولیس", "پیروزی", "persepolis"],
    9: ["فولاد خوزستان", "فولاد", "foolad", "fulad"],
    10: ["سپاهان اصفهان", "سپاهان", "sepahan"],
    11: ["پیکان تهران", "پیکان", "paykan", "peykan"],
    14: ["ملوان بندر انزلی", "ملوان انزلی", "ملوان", "malavan"],
    18: ["تراکتور تبریز", "تراکتورسازی", "تراکتور", "tractor", "tractorsazi"],
    21: ["صنعت نفت آبادان", "صنعت نفت", "نفت آبادان", "sanat naft abadan", "sanat naft"],
    37: ["نساجی مازندران", "نساجی قائمشهر", "نساجی", "nassaji mazandaran", "nassaji", "nasaji"],
    44: ["گل گهر سیرجان", "گل گهر", "gol gohar sirjan", "gol gohar", "golgohar"],
    488: ["استقلال خوزستان", "esteghlal khuzestan", "esteghlal khoozestan"],
    901630: ["خیبر خرم آباد", "خیبر خرم اباد", "خیبر", "kheybar khorramabad", "kheybar"],
    901631: ["آلومینیوم اراک", "الومینیوم اراک", "آلومینیوم", "الومینیوم", "aluminium arak", "aluminum arak", "aluminium"],
    902597: ["مس شهر بابک", "مس شهربابک", "شهربابک", "mes shahr-e babak", "mes shahre babak", "mes shahr babak"],
    902983: ["شمس آذر قزوین", "شمس اذر قزوین", "شمس آذر", "شمس اذر", "shams azar qazvin", "shams azar"],
    903039: ["چادرملو اردکان", "چادرملو", "چادر ملو", "chadormalu ardakan", "chadormalu"],
}

_FA_TO_LATIN_CHAR = {
    "ا": "a", "ب": "b", "پ": "p", "ت": "t", "ط": "t", "ث": "s", "س": "s", "ص": "s",
    "ج": "j", "چ": "ch", "ح": "h", "ه": "h", "خ": "kh", "د": "d", "ذ": "z", "ز": "z",
    "ض": "z", "ظ": "z", "ر": "r", "ژ": "zh", "ش": "sh", "ع": "a", "غ": "gh", "ق": "gh",
    "ف": "f", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n", "و": "o", "ی": "i",
}


def normalize_text(text: str) -> str:
    s = _ARABIC_TO_PERSIAN.sub if False else text.translate(_ARABIC_TO_PERSIAN)
    s = _DIACRITICS_RE.sub("", s)
    s = _ZWNJ_AND_PUNCT_RE.sub(" ", s)
    s = _WHITESPACE_RE.sub(" ", s).strip().lower()
    return s


def compact_fa(text: str) -> str:
    return normalize_text(text).replace(" ", "")


def _latin_skeleton(s: str) -> str:
    s = s.lower()
    s = s.replace("ou", "o").replace("oo", "o").replace("ee", "i").replace("ey", "i").replace("ei", "i")
    s = s.replace("q", "gh").replace("v", "o").replace("w", "o").replace("y", "i").replace("c", "k")
    # Drop interior vowels to reduce transliteration ambiguity (e.g. Hosein vs Hossein vs Husein)
    if not s:
        return ""
    head, tail = s[0], s[1:]
    tail_consonants = re.sub(r"[aeiou]", "", tail)
    # Collapse doubled letters (ss -> s, ll -> l)
    merged = re.sub(r"(.)\1+", r"\1", head + tail_consonants)
    return merged


def _fa_to_latin_skeleton(fa_text: str) -> str:
    norm = normalize_text(fa_text)
    latin = "".join(_FA_TO_LATIN_CHAR.get(ch, "") for ch in norm if ch != " ")
    return _latin_skeleton(latin)


@dataclass
class GroundedEntities:
    teams: list[dict] = field(default_factory=list)
    players: list[dict] = field(default_factory=list)
    coaches: list[dict] = field(default_factory=list)
    referees: list[dict] = field(default_factory=list)
    stadiums: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def format_for_prompt(self) -> str:
        sections: list[str] = []
        if self.teams:
            items = ", ".join(
                f"{t['name']} / {t['name_fa']} (team_id={t['team_id']})" for t in self.teams
            )
            sections.append(f"- Teams: {items}")
        if self.players:
            items = ", ".join(
                f"{p['name_fa']} (player_id={p['player_id']})" for p in self.players
            )
            sections.append(f"- Players: {items}")
        if self.coaches:
            items = ", ".join(
                f"{c['name_fa']} (coach_id={c['coach_id']})" for c in self.coaches
            )
            sections.append(f"- Coaches: {items}")
        if self.referees:
            items = ", ".join(
                f"{r['name_fa']} (referee_id={r['referee_id']})" for r in self.referees
            )
            sections.append(f"- Referees: {items}")
        if self.stadiums:
            items = ", ".join(
                f"{s['name_fa']} (stadium_id={s['stadium_id']})" for s in self.stadiums
            )
            sections.append(f"- Stadiums: {items}")
        if self.notes:
            sections.append("- Notes: " + "; ".join(self.notes))
        if not sections:
            return "(No specific named entities extracted; write general league/aggregate query.)"
        return "\n".join(sections)

    def to_summary_dict(self) -> dict:
        return {
            "teams": self.teams,
            "players": self.players,
            "coaches": self.coaches,
            "referees": self.referees,
            "stadiums": self.stadiums,
            "notes": self.notes,
        }


class EntityGrounder:
    """In-memory read-only entity index built from football.db for semantic/Knowledge-Graph binding."""

    def __init__(self, db_path: Path) -> None:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, check_same_thread=False)
        try:
            self.teams = [
                {"team_id": r[0], "name": r[1], "name_fa": r[2], "city": r[3]}
                for r in con.execute("SELECT team_id, name, name_fa, city FROM team").fetchall()
            ]
            self.players = [
                {"player_id": r[0], "name_fa": r[1]}
                for r in con.execute("SELECT player_id, name_fa FROM player").fetchall()
            ]
            self.coaches = [
                {"coach_id": r[0], "name_fa": r[1]}
                for r in con.execute("SELECT coach_id, name_fa FROM coach").fetchall()
            ]
            self.referees = [
                {"referee_id": r[0], "name_fa": r[1]}
                for r in con.execute("SELECT referee_id, name_fa FROM referee").fetchall()
            ]
            self.stadiums = [
                {"stadium_id": r[0], "name_fa": r[1]}
                for r in con.execute("SELECT stadium_id, name_fa FROM stadium").fetchall()
            ]
        finally:
            con.close()

        self._team_by_id = {t["team_id"]: t for t in self.teams}
        # Build longest-first team alias list
        alias_pairs: list[tuple[str, int]] = []
        for t in self.teams:
            tid = t["team_id"]
            candidates = {
                normalize_text(t["name"]),
                normalize_text(t["name_fa"]),
                *(normalize_text(a) for a in TEAM_EXTRA_ALIASES.get(tid, [])),
            }
            for alias in candidates:
                if alias:
                    alias_pairs.append((alias, tid))
        self._team_aliases = sorted(alias_pairs, key=lambda x: len(x[0]), reverse=True)

        # Precompute compact & phonetic indexes for players, coaches, referees, stadiums
        self._player_index = self._build_person_index(self.players, "player_id")
        self._coach_index = self._build_person_index(self.coaches, "coach_id")
        self._referee_index = self._build_person_index(self.referees, "referee_id")
        self._stadium_index = self._build_person_index(self.stadiums, "stadium_id")

        # Track duplicate Persian names in player table
        name_counts: dict[str, int] = {}
        for p in self.players:
            name_counts[p["name_fa"]] = name_counts.get(p["name_fa"], 0) + 1
        self._duplicate_player_names = {n for n, cnt in name_counts.items() if cnt > 1}

    @staticmethod
    def _build_person_index(records: list[dict], id_key: str) -> list[dict]:
        indexed = []
        for rec in records:
            name = rec["name_fa"]
            if name == "(نامشخص)":
                continue
            norm = normalize_text(name)
            parts = norm.split()
            indexed.append(
                {
                    "record": rec,
                    "id": rec[id_key],
                    "norm": norm,
                    "compact": norm.replace(" ", ""),
                    "last_token": parts[-1] if parts else "",
                    "skeleton": _fa_to_latin_skeleton(name),
                    "last_skeleton": _fa_to_latin_skeleton(parts[-1]) if parts else "",
                }
            )
        return indexed

    def ground(self, question: str, hint_entities: list[str] | None = None) -> GroundedEntities:
        combined_text = question
        if hint_entities:
            combined_text = question + " " + " ".join(hint_entities)
        norm_q = normalize_text(combined_text)
        compact_q = norm_q.replace(" ", "")

        out = GroundedEntities()
        matched_team_ids: set[int] = set()

        # 1. Longest-first team matching (prevents "استقلال خوزستان" matching bare "استقلال")
        remaining_q = f" {norm_q} "
        for alias, tid in self._team_aliases:
            padded_alias = f" {alias} "
            if padded_alias in remaining_q:
                if tid not in matched_team_ids:
                    matched_team_ids.add(tid)
                    out.teams.append(self._team_by_id[tid])
                remaining_q = remaining_q.replace(padded_alias, " ")

        # Derby aliases
        if any(k in norm_q for k in ("tehran derby", "دربی تهران", "شهرآورد", "دربی پایتخت")) or (
            ("دربی" in norm_q or "derby" in norm_q) and not matched_team_ids
        ):
            for tid in (4, 6):
                if tid not in matched_team_ids:
                    matched_team_ids.add(tid)
                    out.teams.append(self._team_by_id[tid])
            out.notes.append("Tehran derby refers to Esteghlal vs Persepolis")

        if any(k in norm_q for k in ("isfahan derby", "دربی اصفهان")):
            for tid in (10, 1):
                if tid not in matched_team_ids:
                    matched_team_ids.add(tid)
                    out.teams.append(self._team_by_id[tid])
            out.notes.append("Isfahan derby refers to Sepahan vs Zob Ahan")

        # 2. Match Persian & English entities for players, coaches, referees, stadiums
        tokens = [t for t in norm_q.split() if len(t) >= 3]
        bigrams = [f"{tokens[i]}{tokens[i + 1]}" for i in range(len(tokens) - 1)]
        en_tokens = [
            t for t in re.findall(r"[a-z]{4,}", norm_q) if t not in _EN_STOPWORDS
        ]
        en_bigrams = [
            f"{en_tokens[i]} {en_tokens[i + 1]}" for i in range(len(en_tokens) - 1)
        ]

        out.players = self._match_category(
            self._player_index, norm_q, compact_q, tokens, bigrams, en_tokens, en_bigrams, limit=8
        )
        out.coaches = self._match_category(
            self._coach_index, norm_q, compact_q, tokens, bigrams, en_tokens, en_bigrams, limit=5
        )
        out.referees = self._match_category(
            self._referee_index, norm_q, compact_q, tokens, bigrams, en_tokens, en_bigrams, limit=5
        )
        out.stadiums = self._match_category(
            self._stadium_index, norm_q, compact_q, tokens, bigrams, en_tokens, en_bigrams, limit=5
        )

        # Warn SQL generator if any matched player shares name_fa with other players
        for p in out.players:
            if p["name_fa"] in self._duplicate_player_names:
                out.notes.append(
                    f"Multiple players share name '{p['name_fa']}'; GROUP BY player_id or inspect team context"
                )
                break

        return out

    @staticmethod
    def _match_category(
        index: list[dict],
        norm_q: str,
        compact_q: str,
        tokens: list[str],
        bigrams: list[str],
        en_tokens: list[str],
        en_bigrams: list[str],
        limit: int = 6,
    ) -> list[dict]:
        scored: list[tuple[float, dict]] = []
        seen_ids: set[int] = set()

        for entry in index:
            rid = entry["id"]
            if rid in seen_ids:
                continue
            comp = entry["compact"]
            norm = entry["norm"]
            last = entry["last_token"]

            # Direct normalized / ZWNJ-free Persian match
            if len(comp) >= 4 and comp in compact_q:
                seen_ids.add(rid)
                scored.append((1.0, entry["record"]))
                continue

            # Surname / multi-word token match (length >= 4 so short common words don't spam)
            if len(last) >= 4 and (last in tokens or any(last == bg for bg in bigrams)):
                # Avoid matching team names as person last names unless full name or distinct
                seen_ids.add(rid)
                scored.append((0.88, entry["record"]))
                continue

            # Check 2-word suffix match against compact_q (e.g. "حسین زاده" -> "امیرحسین حسین زاده")
            parts = norm.split()
            if len(parts) >= 2:
                last_two = "".join(parts[-2:])
                if len(last_two) >= 6 and last_two in compact_q:
                    seen_ids.add(rid)
                    scored.append((0.92, entry["record"]))
                    continue

            # Latin-to-Persian phonetic matching for English questions
            if en_tokens or en_bigrams:
                best_ratio = 0.0
                for eb in en_bigrams:
                    sk = _latin_skeleton(eb.replace(" ", ""))
                    if len(sk) >= 5 and entry["skeleton"]:
                        r = difflib.SequenceMatcher(None, sk, entry["skeleton"]).ratio()
                        best_ratio = max(best_ratio, r)
                for et in en_tokens:
                    sk = _latin_skeleton(et)
                    if len(sk) >= 4 and entry["last_skeleton"]:
                        r = difflib.SequenceMatcher(None, sk, entry["last_skeleton"]).ratio()
                        best_ratio = max(best_ratio, r)
                if best_ratio >= 0.85:
                    seen_ids.add(rid)
                    scored.append((best_ratio * 0.85, entry["record"]))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [rec for _, rec in scored[:limit]]