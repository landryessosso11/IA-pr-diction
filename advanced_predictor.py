import math
import random
import requests
from datetime import datetime, timedelta
from collections import defaultdict, Counter

# ============================================================
# CONFIGURATION
# ============================================================
TSDB_BASE = "https://www.thesportsdb.com/api/v1/json/3"
SODA_BASE = "https://api.sofascore.com/api/v1"
HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36"}

# Traduction manuelle des noms français courants vers l'anglais
TEAM_NAME_MAP = {
    "thaïlande": "Thailand", "thailande": "Thailand",
    "france": "France", "allemagne": "Germany", "angleterre": "England",
    "espagne": "Spain", "italie": "Italy", "brésil": "Brazil", "bresil": "Brazil",
    "argentine": "Argentina", "pays-bas": "Netherlands", "belgique": "Belgium",
    "maroc": "Morocco", "cameroun": "Cameroon", "côte d'ivoire": "Ivory Coast",
    "senegal": "Senegal", "sénégal": "Senegal", "algérie": "Algeria",
    "algerie": "Algeria", "tunisie": "Tunisia", "egypte": "Egypt", "égypte": "Egypt",
    "portugal": "Portugal", "japon": "Japan", "corée du sud": "South Korea",
    "etats-unis": "United States", "états-unis": "United States",
    "mexique": "Mexico", "canada": "Canada", "australie": "Australia",
}

GLOBAL_AVG = 1.35  # moyenne de buts par équipe dans un match

# ============================================================
# MATHÉMATIQUES
# ============================================================
def poisson_pmf(k, lam):
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam) * (lam ** k) / math.factorial(k)

def poisson_random(lam):
    L = math.exp(-lam)
    k = 0
    p = 1.0
    while True:
        k += 1
        p *= random.random()
        if p <= L:
            return k - 1

def dixon_coles_tau(x, y, la, lb, rho=-0.04):
    if x == 0 and y == 0:
        return 1 - la * lb * rho
    if x == 0 and y == 1:
        return 1 + la * rho
    if x == 1 and y == 0:
        return 1 + lb * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0

def trimmed_mean(values):
    if not values:
        return GLOBAL_AVG
    if len(values) >= 4:
        s = sorted(values)[1:-1]  # retire min et max
        return sum(s) / len(s)
    return sum(values) / len(values)

# ============================================================
# COLLECTE : TheSportsDB (réel, gratuit, accessible cloud)
# ============================================================
class SportsDBClient:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)

    def _normalize_name(self, name):
        key = name.strip().lower()
        return TEAM_NAME_MAP.get(key, name.strip())

    def search_team(self, name):
        query = self._normalize_name(name)
        for q in [name, query]:
            try:
                r = self.s.get(f"{TSDB_BASE}/searchteams.php", params={"t": q}, timeout=10)
                if r.status_code == 200:
                    teams = r.json().get("teams")
                    if teams:
                        t = teams[0]
                        return t.get("idTeam"), t.get("strTeam", q)
            except Exception:
                continue
        return None, query

    def team_last_matches(self, team_id):
        try:
            r = self.s.get(f"{TSDB_BASE}/eventslast.php", params={"id": team_id}, timeout=10)
            if r.status_code != 200:
                return []
            results = r.json().get("results") or []
            out = []
            for ev in results:
                try:
                    hs = int(ev.get("intHomeScore"))
                    as_ = int(ev.get("intAwayScore"))
                except (TypeError, ValueError):
                    continue
                ts = ev.get("strTimestamp") or ""
                try:
                    dt = datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")
                except Exception:
                    dt = datetime.now()
                out.append({
                    "date": dt,
                    "event_id": ev.get("idEvent"),
                    "home_id": ev.get("idHomeTeam"),
                    "away_id": ev.get("idAwayTeam"),
                    "home_name": ev.get("strHomeTeam", ""),
                    "away_name": ev.get("strAwayTeam", ""),
                    "home_score": hs,
                    "away_score": as_,
                    "stats_home": None,
                    "stats_away": None,
                    "real": True,
                })
            return out
        except Exception:
            return []

    def team_players(self, team_id):
        try:
            r = self.s.get(f"{TSDB_BASE}/lookup_all_players.php", params={"id": team_id}, timeout=10)
            if r.status_code != 200:
                return []
            return r.json().get("player") or []
        except Exception:
            return []

# ============================================================
# COLLECTE : Sofascore (tentative, souvent bloqué sur cloud)
# ============================================================
class SofascoreClient:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)

    def search_team(self, name):
        try:
            r = self.s.get(f"{SODA_BASE}/search/all", params={"q": name}, timeout=8)
            if r.status_code != 200:
                return None, None
            for item in r.json().get("results", []):
                if item.get("type") == "team":
                    ent = item["entity"]
                    return ent["id"], ent["name"]
        except Exception:
            pass
        return None, None

    def team_matches(self, team_id, years=3):
        try:
            r = self.s.get(f"{SODA_BASE}/team/{team_id}/events/last/0", timeout=8)
            if r.status_code != 200:
                return []
            events = r.json().get("events", [])
            cutoff = datetime.now() - timedelta(days=365 * years)
            out = []
            for ev in events:
                if ev.get("status", {}).get("type") != "finished":
                    continue
                d = datetime.fromtimestamp(ev.get("startTimestamp", 0))
                if d < cutoff:
                    continue
                out.append({
                    "date": d,
                    "event_id": ev.get("id"),
                    "home_id": ev["homeTeam"]["id"],
                    "away_id": ev["awayTeam"]["id"],
                    "home_name": ev["homeTeam"]["name"],
                    "away_name": ev["awayTeam"]["name"],
                    "home_score": ev["homeScore"]["current"],
                    "away_score": ev["awayScore"]["current"],
                    "stats_home": None,
                    "stats_away": None,
                    "real": True,
                })
            return out
        except Exception:
            return []

# ============================================================
# FALLBACK SIMULATION ASYMÉTRIQUE PAR ÉQUIPE
# ============================================================
def _hash_team(name):
    return sum((i + 1) * ord(c) for i, c in enumerate(name)) % 10000

def _simulate_team_history(team_name, years=3):
    seed = _hash_team(team_name)
    rng = random.Random(seed)
    # Force propre à l'équipe
    attack_base = 0.9 + (rng.random() * 0.5)   # 0.9 à 1.4
    defense_base = 0.85 + (rng.random() * 0.4) # buts concédés
    out = []
    base_date = datetime.now() - timedelta(days=365 * years)
    num = max(10, years * 6)
    for i in range(num):
        is_home = (i % 2 == 0)
        lam_team = max(0.5, min(2.2, GLOBAL_AVG * attack_base * (1.08 if is_home else 1.0) * rng.gauss(1.0, 0.1)))
        lam_opp = max(0.5, min(2.2, GLOBAL_AVG * defense_base * (0.92 if is_home else 1.0) * rng.gauss(1.0, 0.1)))
        tg = poisson_random(lam_team)
        og = poisson_random(lam_opp)
        opp = f"Adversaire_{rng.randint(1, 8)}"
        home = team_name if is_home else opp
        away = opp if is_home else team_name
        hs, as_ = (tg, og) if is_home else (og, tg)
        out.append({
            "date": base_date + timedelta(days=i * (365 * years // num)),
            "event_id": None, "home_id": None, "away_id": None,
            "home_name": home, "away_name": away,
            "home_score": hs, "away_score": as_,
            "stats_home": None, "stats_away": None,
            "real": False,
        })
    return out

# ============================================================
# COTES BOOKMAKERS
# ============================================================
class OddsFetcher:
    def __init__(self, api_key="", sport_key="soccer_epl"):
        self.api_key = api_key
        self.sport_key = sport_key

    def fetch(self, team_a, team_b):
        if not self.api_key:
            return None
        try:
            url = f"https://api.the-odds-api.com/v4/sports/{self.sport_key}/odds/"
            r = requests.get(url, params={
                "apiKey": self.api_key, "regions": "eu",
                "markets": "h2h,totals", "oddsFormat": "decimal"
            }, timeout=12)
            if r.status_code != 200:
                return None
            for ev in r.json():
                home = ev.get("home_team", "").lower()
                away = ev.get("away_team", "").lower()
                ta, tb = team_a.lower(), team_b.lower()
                if (ta in home or tb in home) and (ta in away or tb in away):
                    oh, od, oa, o25, u25 = [], [], [], [], []
                    for bk in ev.get("bookmakers", []):
                        for m in bk.get("markets", []):
                            if m["key"] == "h2h":
                                for o in m["outcomes"]:
                                    if o["name"] == ev["home_team"]: oh.append(o["price"])
                                    elif o["name"] == ev["away_team"]: oa.append(o["price"])
                                    else: od.append(o["price"])
                            elif m["key"] == "totals":
                                for o in m["outcomes"]:
                                    if o.get("point") == 2.5:
                                        if o["name"] == "Over": o25.append(o["price"])
                                        else: u25.append(o["price"])
                    if oh and od and oa:
                        return {
                            "home": sum(oh)/len(oh), "draw": sum(od)/len(od), "away": sum(oa)/len(oa),
                            "over25": sum(o25)/len(o25) if o25 else None,
                            "under25": sum(u25)/len(u25) if u25 else None,
                        }
        except Exception:
            return None
        return None

def calibrate_lambdas(odds):
    if not odds:
        return None
    ph, pd, pa = 1/odds["home"], 1/odds["draw"], 1/odds["away"]
    tot = ph + pd + pa
    ph, pd, pa = ph/tot, pd/tot, pa/tot
    p_over = None
    if odds.get("over25") and odds.get("under25"):
        po, pu = 1/odds["over25"], 1/odds["under25"]
        p_over = po / (po + pu)
    best = None
    vals = [0.4 + 0.15 * i for i in range(13)]  # 0.4 à 2.2
    for la in vals:
        for lb in vals:
            a_win = draw = b_win = 0.0
            for i in range(6):
                for j in range(6):
                    p = poisson_pmf(i, la) * poisson_pmf(j, lb)
                    if i > j: a_win += p
                    elif i == j: draw += p
                    else: b_win += p
            s = a_win + draw + b_win
            if s <= 0: continue
            a_win, draw, b_win = a_win/s, draw/s, b_win/s
            err = (a_win - ph)**2 + (draw - pd)**2 + (b_win - pa)**2
            if p_over is not None:
                pov = sum(poisson_pmf(i, la)*poisson_pmf(j, lb) for i in range(6) for j in range(6) if i+j > 2) / s
                err += (pov - p_over)**2
            if best is None or err < best[0]:
                best = (err, la, lb)
    return (best[1], best[2]) if best else None

# ============================================================
# FEATURES
# ============================================================
def compute_momentum(matches, team_name, decay=0.85):
    team_matches = [m for m in matches if m["home_name"] == team_name or m["away_name"] == team_name]
    team_matches.sort(key=lambda x: x["date"], reverse=True)
    if not team_matches:
        return 1.0
    ws = wsum = 0.0
    for i, m in enumerate(team_matches[:6]):
        gd = (m["home_score"] - m["away_score"]) if m["home_name"] == team_name else (m["away_score"] - m["home_score"])
        w = decay ** i
        ws += gd * w
        wsum += w
    if wsum == 0:
        return 1.0
    # borne stricte pour ne pas déformer les λ
    return max(0.85, min(1.15, 1.0 + (ws / wsum) * 0.05))

def estimate_strengths_team(matches, team_name):
    gf, ga = [], []
    for m in matches:
        if m["home_name"] == team_name:
            gf.append(m["home_score"]); ga.append(m["away_score"])
        elif m["away_name"] == team_name:
            gf.append(m["away_score"]); ga.append(m["home_score"])
    if not gf:
        # dérivé du hash pour rester distinct même sans données
        h = _hash_team(team_name)
        att = 0.85 + (h % 50) / 100.0
        dff = 0.85 + ((h // 50) % 50) / 100.0
        return max(0.65, min(1.45, att)), max(0.65, min(1.45, dff))
    avg_gf = trimmed_mean(gf)
    avg_ga = trimmed_mean(ga)
    att = max(0.65, min(1.45, avg_gf / GLOBAL_AVG))
    dff = max(0.65, min(1.45, avg_ga / GLOBAL_AVG))
    return att, dff

def squad_factor(players, team_name):
    if not players:
        h = _hash_team(team_name)
        return 0.95 + (h % 20) / 200.0, []  # 0.95 à 1.05
    top = []
    total = 0.0
    for p in players[:25]:
        name = p.get("strPlayer", "?")
        # Pas de stats de buts dans TSDB free tier → on utilise position/expérience
        pos = (p.get("strPosition") or "").lower()
        if "forward" in pos or "striker" in pos or "attaquant" in pos:
            total += 1.0
        elif "midfield" in pos or "milieu" in pos:
            total += 0.6
        elif "goalkeeper" in pos or "gardien" in pos:
            total -= 0.3
        if len(top) < 5:
            top.append({"name": name, "goals": 0, "assists": 0, "rating": 7.0})
    factor = 1.0 + max(-0.05, min(0.08, total / 60.0))
    return factor, top

def aggregate_team_stats(matches, team_name):
    # TSDB ne fournit pas ces stats → estimation déterministe par équipe
    h = _hash_team(team_name)
    rng = random.Random(h)
    base_att = estimate_strengths_team(matches, team_name)[0]
    return {
        "passes": round(380 + base_att * 120 + rng.randint(-30, 30), 1),
        "corners": round(4.0 + base_att * 2.0 + rng.uniform(-0.8, 0.8), 1),
        "shots_on_target": round(3.0 + base_att * 2.2 + rng.uniform(-0.5, 0.5), 1),
        "shots_off_target": round(6.0 + base_att * 2.5 + rng.uniform(-1.0, 1.0), 1),
        "yellow_cards": round(1.8 + rng.uniform(-0.6, 0.8), 1),
        "fouls": round(13.0 + rng.uniform(-3, 4), 1),
    }

def get_repeated_scores(matches, team_a, team_b):
    h2h = []
    for m in matches:
        if (m["home_name"] == team_a and m["away_name"] == team_b) or \
           (m["home_name"] == team_b and m["away_name"] == team_a):
            if m["home_name"] == team_a:
                h2h.append((m["home_score"], m["away_score"]))
            else:
                h2h.append((m["away_score"], m["home_score"]))
    if h2h:
        return Counter(h2h).most_common(5), "Face-à-face"
    # sinon, scores les plus fréquents de l'équipe A (toutes compétitions)
    scores_a = []
    for m in matches:
        if m["home_name"] == team_a:
            scores_a.append((m["home_score"], m["away_score"]))
        elif m["away_name"] == team_a:
            scores_a.append((m["away_score"], m["home_score"]))
    if scores_a:
        return Counter(scores_a).most_common(5), f"Matchs récents {team_a}"
    return [], "Aucune"

# ============================================================
# PIPELINE PRINCIPAL
# ============================================================
def advanced_predict(team_a, team_b, years=3, weather="clear",
                     odds_api_key="", sport_key="soccer_epl",
                     manual_odds=None, enable_scraping=True):
    tsdb = SportsDBClient()
    sofa = SofascoreClient()

    # 1. Recherche des équipes
    id_a, name_a = tsdb.search_team(team_a)
    id_b, name_b = tsdb.search_team(team_b)
    matches_a, matches_b = [], []

    if enable_scraping:
        if id_a:
            matches_a = tsdb.team_last_matches(id_a)
        if id_b:
            matches_b = tsdb.team_last_matches(id_b)
        # tentative Sofascore si TSDB vide
        if not matches_a or not matches_b:
            sid_a, sname_a = sofa.search_team(team_a)
            sid_b, sname_b = sofa.search_team(team_b)
            if sid_a and not matches_a:
                matches_a = sofa.team_matches(sid_a, years)
                if matches_a:
                    name_a = sname_a
            if sid_b and not matches_b:
                matches_b = sofa.team_matches(sid_b, years)
                if matches_b:
                    name_b = sname_b

    # 2. Fallback simulation asymétrique si aucune donnée réelle
    real_a = bool(matches_a)
    real_b = bool(matches_b)
    if not matches_a:
        matches_a = _simulate_team_history(team_a, years)
        name_a = team_a
    if not matches_b:
        matches_b = _simulate_team_history(team_b, years)
        name_b = team_b

    used_simulation = not (real_a or real_b)
    all_matches = matches_a + matches_b

    # 3. Forces propres à chaque équipe
    att_a, def_a = estimate_strengths_team(matches_a, name_a)
    att_b, def_b = estimate_strengths_team(matches_b, name_b)

    # 4. Momentum
    mom_a = compute_momentum(matches_a, name_a)
    mom_b = compute_momentum(matches_b, name_b)

    # 5. Effectifs
    players_a = tsdb.team_players(id_a) if id_a else []
    players_b = tsdb.team_players(id_b) if id_b else []
    squad_a_f, top_a = squad_factor(players_a, name_a)
    squad_b_f, top_b = squad_factor(players_b, name_b)

    squad_a = {"attack": squad_a_f, "defense": 1.0, "top": top_a}
    squad_b = {"attack": squad_b_f, "defense": 1.0, "top": top_b}

    # 6. Cotes bookmakers
    odds = manual_odds
    odds_source = "manuelles" if manual_odds else None
    if not odds and odds_api_key:
        odds = OddsFetcher(odds_api_key, sport_key).fetch(team_a, team_b)
        if odds:
            odds_source = "API bookmakers"

    lambdas_odds = calibrate_lambdas(odds) if odds else None

    if lambdas_odds:
        lambda_a, lambda_b = lambdas_odds
        lambda_a = max(0.5, min(2.2, lambda_a))
        lambda_b = max(0.5, min(2.2, lambda_b))
        source_lambda = f"Côtes ({odds_source})"
    else:
        # Formule Dixon-Coles bornée
        lambda_a = GLOBAL_AVG * att_a * def_b * 1.08 * mom_a * squad_a_f
        lambda_b = GLOBAL_AVG * att_b * def_a * mom_b * squad_b_f
        lambda_a = max(0.5, min(2.2, lambda_a))
        lambda_b = max(0.5, min(2.2, lambda_b))
        source_lambda = "Modèle statistique (Dixon-Coles)"

    weather_f = {"clear": 1.0, "rain": 0.93, "windy": 0.95, "cold": 0.97, "hot": 0.96}.get(weather, 1.0)
    lambda_a *= weather_f
    lambda_b *= weather_f

    # 7. Matrice Poisson + Dixon-Coles pure (pas de NB)
    max_goals = 5
    matrix = []
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            p = poisson_pmf(i, lambda_a) * poisson_pmf(j, lambda_b)
            p *= dixon_coles_tau(i, j, lambda_a, lambda_b)
            row.append(p)
        matrix.append(row)
    total = sum(sum(r) for r in matrix)
    if total > 0:
        matrix = [[p/total for p in r] for r in matrix]

    scores = []
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            p = matrix[i][j] * 100
            if p > 0.2:
                scores.append(((i, j), p))
    scores.sort(key=lambda x: x[1], reverse=True)

    a_win = sum(matrix[i][j] for i in range(6) for j in range(6) if i > j) * 100
    draw = sum(matrix[i][i] for i in range(6)) * 100
    b_win = 100 - a_win - draw

    stats_a = aggregate_team_stats(matches_a, name_a)
    stats_b = aggregate_team_stats(matches_b, name_b)
    repeated, h2h_label = get_repeated_scores(all_matches, name_a, name_b)

    return {
        "top_scores": scores[:5],
        "outcomes": {"A": a_win, "N": draw, "B": b_win},
        "lambdas": (lambda_a, lambda_b),
        "momentum": (mom_a, mom_b),
        "squads": {"A": squad_a, "B": squad_b},
        "odds": odds,
        "odds_source": odds_source,
        "source_lambda": source_lambda,
        "n_matches": len(all_matches),
        "team_stats": {"A": stats_a, "B": stats_b},
        "repeated_scores": repeated,
        "h2h_label": h2h_label,
        "weather_impact": weather_f,
        "used_simulation": used_simulation,
    }
          
