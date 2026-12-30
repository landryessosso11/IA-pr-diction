import math
import random
import requests
from datetime import datetime, timedelta
from collections import defaultdict, Counter

SODA = "https://api.sofascore.com/api/v1"
HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36"}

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

def nb_pmf(k, mu, r=6.0):
    if mu <= 0:
        return 1.0 if k == 0 else 0.0
    p = mu / (mu + r)
    return (math.gamma(k + r) / (math.gamma(k + 1) * math.gamma(r))) * ((1 - p) ** r) * (p ** k)

def score_pmf(k, mu):
    """Mélange contrôlé : 75% Poisson + 25% Negative Binomial."""
    return 0.75 * poisson_pmf(k, mu) + 0.25 * nb_pmf(k, mu, r=6.0)

def dixon_coles_tau(x, y, lambda_h, lambda_a, rho=-0.03):
    if x == 0 and y == 0:
        return 1 - lambda_h * lambda_a * rho
    if x == 0 and y == 1:
        return 1 + lambda_h * rho
    if x == 1 and y == 0:
        return 1 + lambda_a * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0

class SofascoreClient:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)

    def search_team(self, name):
        try:
            r = self.s.get(f"{SODA}/search/all", params={"q": name}, timeout=10)
            if r.status_code != 200:
                return None
            for item in r.json().get("results", []):
                if item.get("type") == "team":
                    ent = item["entity"]
                    return ent["id"], ent["name"]
        except Exception:
            pass
        return None

    def _fetch_event_stats(self, event_id):
        default = {
            'passes': 0, 'corners': 0, 'shots_on_target': 0,
            'shots_off_target': 0, 'yellow_cards': 0, 'fouls': 0
        }
        try:
            r = self.s.get(f"{SODA}/event/{event_id}/statistics", timeout=10)
            if r.status_code != 200:
                return None, None
            stats_all = r.json().get("statistics", [])
            home_vals = dict(default)
            away_vals = dict(default)
            for group in stats_all:
                for item in group.get("statisticsItems", []):
                    name = item.get("name", "").lower()
                    key = None
                    if "pass" in name and "accurate" not in name:
                        key = "passes"
                    elif "corner" in name:
                        key = "corners"
                    elif "shot on target" in name:
                        key = "shots_on_target"
                    elif "shot off target" in name:
                        key = "shots_off_target"
                    elif "yellow card" in name:
                        key = "yellow_cards"
                    elif "foul" in name:
                        key = "fouls"
                    if key:
                        home_vals[key] = item.get("home", default[key]) or default[key]
                        away_vals[key] = item.get("away", default[key]) or default[key]
            return home_vals, away_vals
        except Exception:
            return None, None

    def team_matches(self, team_id, years=3, with_stats=True, max_stats_matches=5):
        try:
            r = self.s.get(f"{SODA}/team/{team_id}/events/last/0", timeout=10)
            if r.status_code != 200:
                return []
            events = r.json().get("events", [])
            cutoff = datetime.now() - timedelta(days=365 * years)
            out = []
            stats_fetched = 0
            for ev in events:
                if ev.get("status", {}).get("type") != "finished":
                    continue
                d = datetime.fromtimestamp(ev.get("startTimestamp", 0))
                if d < cutoff:
                    continue
                match = {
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
                }
                if with_stats and ev.get("id") and stats_fetched < max_stats_matches:
                    sh, sa = self._fetch_event_stats(ev["id"])
                    if sh and sa:
                        match["stats_home"] = sh
                        match["stats_away"] = sa
                        stats_fetched += 1
                out.append(match)
            return out
        except Exception:
            return []

    def top_players(self, team_id):
        try:
            r = self.s.get(f"{SODA}/team/{team_id}/top-players/overall", timeout=10)
            if r.status_code != 200:
                return None
            data = r.json().get("topPlayers", {})
            players = {}
            def add_list(lst, stat_key):
                for p in lst or []:
                    pid = p.get("player", {}).get("id")
                    if not pid:
                        continue
                    if pid not in players:
                        players[pid] = {
                            "name": p.get("player", {}).get("name", "?"),
                            "goals": 0, "assists": 0, "rating": 0.0
                        }
                    players[pid][stat_key] = p.get(stat_key, 0) or 0
            add_list(data.get("goals", []), "goals")
            add_list(data.get("assists", []), "assists")
            add_list(data.get("rating", []), "rating")
            if not players:
                return None
            for pl in players.values():
                pl["rating"] = float(pl["rating"] or 0.0)
            return list(players.values())
        except Exception:
            return None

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
                "apiKey": self.api_key,
                "regions": "eu",
                "markets": "h2h,totals",
                "oddsFormat": "decimal"
            }, timeout=15)
            if r.status_code != 200:
                return None
            for ev in r.json():
                home = ev.get("home_team", "").lower()
                away = ev.get("away_team", "").lower()
                if (team_a.lower() in home and team_b.lower() in away) or \
                   (team_a.lower() in away and team_b.lower() in home):
                    odds_h, odds_d, odds_a = [], [], []
                    over25, under25 = [], []
                    for bk in ev.get("bookmakers", []):
                        for m in bk.get("markets", []):
                            if m.get("key") == "h2h":
                                for o in m.get("outcomes", []):
                                    if o["name"] == ev["home_team"]:
                                        odds_h.append(o["price"])
                                    elif o["name"] == ev["away_team"]:
                                        odds_a.append(o["price"])
                                    else:
                                        odds_d.append(o["price"])
                            elif m.get("key") == "totals":
                                for o in m.get("outcomes", []):
                                    if o.get("point") == 2.5:
                                        if o["name"] == "Over":
                                            over25.append(o["price"])
                                        else:
                                            under25.append(o["price"])
                    if odds_h and odds_a and odds_d:
                        return {
                            "home": sum(odds_h) / len(odds_h),
                            "draw": sum(odds_d) / len(odds_d),
                            "away": sum(odds_a) / len(odds_a),
                            "over25": sum(over25) / len(over25) if over25 else None,
                            "under25": sum(under25) / len(under25) if under25 else None,
                        }
        except Exception:
            return None
        return None

def calibrate_lambdas(odds, max_goals=8):
    if not odds:
        return None
    ph = 1 / odds["home"]
    pd = 1 / odds["draw"]
    pa = 1 / odds["away"]
    tot = ph + pd + pa
    ph, pd, pa = ph / tot, pd / tot, pa / tot
    p_over = None
    if odds.get("over25") and odds.get("under25"):
        po = 1 / odds["over25"]
        pu = 1 / odds["under25"]
        p_over = po / (po + pu)

    best = None
    vals = [0.3 + 0.2 * i for i in range(15)]
    for la in vals:
        for lb in vals:
            a_win = 0.0
            draw = 0.0
            b_win = 0.0
            for i in range(max_goals + 1):
                for j in range(max_goals + 1):
                    p = poisson_pmf(i, la) * poisson_pmf(j, lb)
                    if i > j:
                        a_win += p
                    elif i == j:
                        draw += p
                    else:
                        b_win += p
            s = a_win + draw + b_win
            if s <= 0:
                continue
            a_win /= s
            draw /= s
            b_win /= s
            err = (a_win - ph) ** 2 + (draw - pd) ** 2 + (b_win - pa) ** 2
            if p_over is not None:
                pov = 0.0
                for i in range(max_goals + 1):
                    for j in range(max_goals + 1):
                        if i + j > 2:
                            pov += poisson_pmf(i, la) * poisson_pmf(j, lb)
                pov /= s
                err += (pov - p_over) ** 2
            if best is None or err < best[0]:
                best = (err, la, lb)
    if best:
        return best[1], best[2]
    return None

def estimate_strengths(all_matches):
    goals_for = defaultdict(list)
    goals_against = defaultdict(list)
    for m in all_matches:
        goals_for[m["home_name"]].append(m["home_score"])
        goals_against[m["home_name"]].append(m["away_score"])
        goals_for[m["away_name"]].append(m["away_score"])
        goals_against[m["away_name"]].append(m["home_score"])
    total_goals = sum(sum(v) for v in goals_for.values())
    n_team_matches = sum(len(v) for v in goals_for.values())
    global_avg = total_goals / n_team_matches if n_team_matches else 1.3
    global_avg = max(0.8, min(1.8, global_avg))
    strengths = {}
    for team in goals_for:
        gf = sum(goals_for[team]) / len(goals_for[team])
        ga = sum(goals_against[team]) / len(goals_against[team])
        strengths[team] = {
            "attack": max(0.3, min(2.5, gf / global_avg)),
            "defense": max(0.3, min(2.5, ga / global_avg))
        }
    return strengths, global_avg

def compute_momentum(matches, team_name, decay=0.9):
    team_matches = [m for m in matches
                    if m["home_name"] == team_name or m["away_name"] == team_name]
    team_matches.sort(key=lambda x: x["date"], reverse=True)
    if not team_matches:
        return 1.0
    ws = 0.0
    wsum = 0.0
    for i, m in enumerate(team_matches[:10]):
        if m["home_name"] == team_name:
            gd = m["home_score"] - m["away_score"]
        else:
            gd = m["away_score"] - m["home_score"]
        w = decay ** i
        ws += gd * w
        wsum += w
    if wsum == 0:
        return 1.0
    return max(0.85, min(1.15, 1.0 + (ws / wsum) * 0.04))

def aggregate_team_stats(matches, team_name):
    stats_list = []
    for m in matches:
        if m["home_name"] == team_name and m.get("stats_home"):
            stats_list.append(m["stats_home"])
        elif m["away_name"] == team_name and m.get("stats_away"):
            stats_list.append(m["stats_away"])
    if not stats_list:
        return None
    keys = ["passes", "corners", "shots_on_target",
            "shots_off_target", "yellow_cards", "fouls"]
    n = len(stats_list)
    return {k: sum(s.get(k, 0) for s in stats_list) / n for k in keys}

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
    all_scores = [(m["home_score"], m["away_score"]) for m in matches]
    return Counter(all_scores).most_common(5), "Toutes compétitions"

def analyze_squad(players):
    if not players:
        return {"attack": 1.0, "defense": 1.0, "top": []}
    attack_sum = 0.0
    rating_sum = 0.0
    top = []
    n = max(1, len(players))
    for p in players:
        goals = p.get("goals", 0) or 0
        assists = p.get("assists", 0) or 0
        rating = float(p.get("rating", 0.0) or 0.0)
        attack_sum += goals * 0.5 + assists * 0.3
        rating_sum += rating
        top.append({
            "name": p.get("name", "?"),
            "goals": goals,
            "assists": assists,
            "rating": round(rating, 2)
        })
    top.sort(key=lambda x: (x["goals"] + x["assists"], x["rating"]), reverse=True)
    avg_attack = attack_sum / n
    avg_rating = rating_sum / n
    attack_factor = 1.0 + min(0.08, max(-0.05, avg_attack / 15.0))
    defense_factor = 1.0 + min(0.06, max(-0.04, (avg_rating - 6.8) / 20.0))
    return {"attack": attack_factor, "defense": defense_factor, "top": top[:5]}

def _simulate_all(team_a, team_b, years):
    seed = sum(ord(c) for c in (team_a + team_b)) % (2 ** 32)
    random.seed(seed)
    out = []
    base = datetime.now() - timedelta(days=365 * years)
    num = max(12, years * 12)
    for i in range(num):
        home = team_a if i % 2 == 0 else team_b
        away = team_b if i % 2 == 0 else team_a
        lam_h = max(0.4, min(2.6, random.gauss(1.4, 0.25)))
        lam_a = max(0.3, min(2.4, random.gauss(1.15, 0.25)))
        hg = min(7, poisson_random(lam_h))
        ag = min(7, poisson_random(lam_a))
        stats_h = {
            "passes": random.randint(280, 620),
            "corners": random.randint(2, 9),
            "shots_on_target": random.randint(2, 7),
            "shots_off_target": random.randint(4, 11),
            "yellow_cards": random.randint(0, 4),
            "fouls": random.randint(9, 20),
        }
        stats_a = {
            "passes": random.randint(260, 600),
            "corners": random.randint(1, 8),
            "shots_on_target": random.randint(1, 6),
            "shots_off_target": random.randint(3, 10),
            "yellow_cards": random.randint(0, 4),
            "fouls": random.randint(9, 20),
        }
        out.append({
            "date": base + timedelta(days=i * (365 * years // num)),
            "event_id": None,
            "home_id": None,
            "away_id": None,
            "home_name": home,
            "away_name": away,
            "home_score": hg,
            "away_score": ag,
            "stats_home": stats_h,
            "stats_away": stats_a,
        })
    return out

def advanced_predict(team_a, team_b, years=3, weather="clear",
                     odds_api_key="", sport_key="soccer_epl",
                     manual_odds=None, enable_scraping=True):
    client = SofascoreClient()
    id_a = id_b = None
    name_a, name_b = team_a, team_b
    if enable_scraping:
        res_a = client.search_team(team_a)
        res_b = client.search_team(team_b)
        if res_a:
            id_a, name_a = res_a
        if res_b:
            id_b, name_b = res_b

    matches_a = client.team_matches(id_a, years) if id_a else []
    matches_b = client.team_matches(id_b, years) if id_b else []
    all_matches = matches_a + matches_b

    if all_matches:
        seen = set()
        dedup = []
        for m in all_matches:
            eid = m.get("event_id")
            if eid is None or eid not in seen:
                if eid is not None:
                    seen.add(eid)
                dedup.append(m)
        all_matches = dedup

    used_simulation = False
    if not all_matches:
        all_matches = _simulate_all(team_a, team_b, years)
        name_a, name_b = team_a, team_b
        used_simulation = True

    strengths, global_avg = estimate_strengths(all_matches)
    sa = strengths.get(name_a, {"attack": 1.0, "defense": 1.0})
    sb = strengths.get(name_b, {"attack": 1.0, "defense": 1.0})

    mom_a = compute_momentum(all_matches, name_a)
    mom_b = compute_momentum(all_matches, name_b)

    players_a = client.top_players(id_a) if (id_a and not used_simulation) else None
    players_b = client.top_players(id_b) if (id_b and not used_simulation) else None
    squad_a = analyze_squad(players_a)
    squad_b = analyze_squad(players_b)

    odds = manual_odds
    odds_source = "manuelles" if manual_odds else None
    if not odds:
        fetcher = OddsFetcher(api_key=odds_api_key, sport_key=sport_key)
        auto = fetcher.fetch(team_a, team_b)
        if auto:
            odds = auto
            odds_source = "API bookmakers"

    lambdas_from_odds = calibrate_lambdas(odds) if odds else None

    if lambdas_from_odds:
        lambda_a, lambda_b = lambdas_from_odds
        lambda_a = max(0.25, min(3.2, lambda_a))
        lambda_b = max(0.25, min(3.2, lambda_b))
        source_lambda = f"Côtes ({odds_source})"
    else:
        lambda_a = global_avg * sa["attack"] * sb["defense"] * 1.10 * mom_a * squad_a["attack"] / max(0.9, squad_b["defense"])
        lambda_b = global_avg * sb["attack"] * sa["defense"] * mom_b * squad_b["attack"] / max(0.9, squad_a["defense"])
        lambda_a = max(0.25, min(3.0, lambda_a))
        lambda_b = max(0.25, min(3.0, lambda_b))
        source_lambda = "Stats 3 ans + momentum + effectifs"

    weather_f = {"clear": 1.0, "rain": 0.93, "windy": 0.95,
                 "cold": 0.97, "hot": 0.96}.get(weather, 1.0)
    lambda_a *= weather_f
    lambda_b *= weather_f

    max_goals = 8
    matrix = []
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            p = score_pmf(i, lambda_a) * score_pmf(j, lambda_b)
            p *= dixon_coles_tau(i, j, lambda_a, lambda_b)
            row.append(p)
        matrix.append(row)

    total = sum(sum(row) for row in matrix)
    if total > 0:
        matrix = [[p / total for p in row] for row in matrix]

    scores = []
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            p = matrix[i][j] * 100
            if p > 0.2:
                scores.append(((i, j), p))
    scores.sort(key=lambda x: x[1], reverse=True)

    a_win = sum(matrix[i][j] for i in range(max_goals + 1)
                for j in range(max_goals + 1) if i > j) * 100
    draw = sum(matrix[i][i] for i in range(max_goals + 1)) * 100
    b_win = 100 - a_win - draw

    team_stats_a = aggregate_team_stats(all_matches, name_a)
    team_stats_b = aggregate_team_stats(all_matches, name_b)
    repeated, h2h_label = get_repeated_scores(all_matches, name_a, name_b)

    return {
        "top_scores": scores[:15],
        "outcomes": {"A": a_win, "N": draw, "B": b_win},
        "lambdas": (lambda_a, lambda_b),
        "momentum": (mom_a, mom_b),
        "squads": {"A": squad_a, "B": squad_b},
         "odds": odds,
        "odds_source": odds_source,
        "source_lambda": source_lambda,
        "n_matches": len(all_matches),
        "team_stats": {"A": team_stats_a, "B": team_stats_b},
        "repeated_scores": repeated,
        "h2h_label": h2h_label,
        "weather_impact": weather_f,
        "used_simulation": used_simulation,
    }
