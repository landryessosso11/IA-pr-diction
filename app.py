import streamlit as st
import math
import random
import time
from datetime import datetime, timedelta
from collections import Counter

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

# ============================================================
# CONFIGURATION
# ============================================================
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
}

# Clés API optionnelles (à ajouter dans st.secrets si disponibles)
try:
    BESOCCER_KEY = st.secrets.get("BESOCCER_KEY", "")
except Exception:
    BESOCCER_KEY = ""

try:
    FOOTYSTATS_KEY = st.secrets.get("FOOTYSTATS_KEY", "")
except Exception:
    FOOTYSTATS_KEY = ""

# ============================================================
# 1. SCRAPING SOFASCORE (API interne, sans clé)
# ============================================================

class SofascoreScraper:
    BASE = "https://api.sofascore.com/api/v1"

    def _get(self, url, timeout=10):
        if not HAS_REQUESTS:
            return None
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    def search_team(self, name):
        data = self._get(f"{self.BASE}/search/all?q={name.replace(' ', '%20')}")
        if not data:
            return None, None
        for res in data.get("results", []):
            if res.get("type") == "team":
                ent = res.get("entity", {})
                return ent.get("id"), ent.get("name")
        return None, None

    def last_events(self, team_id, limit=40):
        data = self._get(f"{self.BASE}/team/{team_id}/events/last/0")
        if not data:
            return []
        events = data.get("events", [])
        finished = [e for e in events if e.get("status", {}).get("type") == "finished"]
        return finished[:limit]

    def match_stats(self, event_id):
        data = self._get(f"{self.BASE}/event/{event_id}/statistics")
        if not data:
            return None
        stats = data.get("statistics", [])
        if not stats:
            return None
        all_period = None
        for s in stats:
            if s.get("period") == "ALL":
                all_period = s
                break
        if not all_period:
            return None
        items = []
        for grp in all_period.get("groups", []):
            items.extend(grp.get("statisticsItems", []))

        def find(keywords):
            for it in items:
                n = it.get("name", "").lower()
                for kw in keywords:
                    if kw in n:
                        return self._to_int(it.get("home")), self._to_int(it.get("away"))
            return None, None

        shots_total = find(["total shots"])
        shots_on = find(["shots on target"])
        shots_off = find(["shots off target"])
        corners = find(["corner kicks", "corners"])
        fouls = find(["fouls"])
        yellows = find(["yellow cards"])
        passes = find(["accurate passes", "total passes", "passes"])

        def pick(pair, idx):
            return pair[idx] if pair and pair[idx] is not None else 0

        total_h, total_a = pick(shots_total, 0), pick(shots_total, 1)
        on_h, on_a = pick(shots_on, 0), pick(shots_on, 1)
        off_h, off_a = pick(shots_off, 0), pick(shots_off, 1)
        if off_h == 0 and total_h > 0 and on_h > 0:
            off_h = max(0, total_h - on_h)
        if off_a == 0 and total_a > 0 and on_a > 0:
            off_a = max(0, total_a - on_a)

        return {
            "home": {
                "passes": pick(passes, 0),
                "corners": pick(corners, 0),
                "shots_on_target": on_h,
                "shots_off_target": off_h,
                "yellow_cards": pick(yellows, 0),
                "fouls": pick(fouls, 0),
            },
            "away": {
                "passes": pick(passes, 1),
                "corners": pick(corners, 1),
                "shots_on_target": on_a,
                "shots_off_target": off_a,
                "yellow_cards": pick(yellows, 1),
                "fouls": pick(fouls, 1),
            },
        }

    @staticmethod
    def _to_int(val):
        if val is None:
            return None
        if isinstance(val, int):
            return val
        s = str(val).replace("%", "").strip()
        try:
            return int(float(s))
        except Exception:
            return None

    def collect_h2h(self, team_a, team_b, years=3, max_matches=20):
        id_a, _ = self.search_team(team_a)
        id_b, _ = self.search_team(team_b)
        if not id_a or not id_b:
            return None

        events_a = self.last_events(id_a, limit=50)
        events_b = self.last_events(id_b, limit=50)

        cutoff = datetime.now() - timedelta(days=years * 365)
        seen = set()
        h2h = []
        for e in events_a + events_b:
            eid = e.get("id")
            if not eid or eid in seen:
                continue
            seen.add(eid)
            home = e.get("homeTeam", {}).get("id")
            away = e.get("awayTeam", {}).get("id")
            if {home, away} != {id_a, id_b}:
                continue
            try:
                dt = datetime.fromtimestamp(e.get("startTimestamp", 0))
            except Exception:
                continue
            if dt < cutoff:
                continue
            h2h.append((dt, e))

        h2h.sort(key=lambda x: x[0], reverse=True)
        h2h = h2h[:max_matches]
        if not h2h:
            return None

        matches = []
        for dt, e in h2h:
            stats = self.match_stats(e.get("id"))
            if stats is None:
                continue
            home_id = e.get("homeTeam", {}).get("id")
            score_home = e.get("homeScore", {}).get("current", 0) or 0
            score_away = e.get("awayScore", {}).get("current", 0) or 0
            if home_id == id_a:
                score_a, score_b = score_home, score_away
                stats_a, stats_b = stats["home"], stats["away"]
            else:
                score_a, score_b = score_away, score_home
                stats_a, stats_b = stats["away"], stats["home"]
            matches.append({
                "date": dt,
                "team_a": team_a, "team_b": team_b,
                "score_a": score_a, "score_b": score_b,
                "stats_a": stats_a, "stats_b": stats_b,
                "weather": "clear",
                "source": "Sofascore",
            })
        return matches if matches else None


# ============================================================
# 2. COLLECTEUR PRINCIPAL (Sofascore + BeSoccer/FootyStats + simulation)
# ============================================================

class DataCollector:
    def __init__(self, enable_scraping=True):
        self.enable_scraping = enable_scraping and HAS_REQUESTS
        self.sofa = SofascoreScraper()

    def get_historical_matches(self, team_a, team_b, years=3):
        if self.enable_scraping:
            # 1) Sofascore (sans clé)
            try:
                data = self.sofa.collect_h2h(team_a, team_b, years=years)
                if data:
                    return data, "Sofascore (scraping réel)"
            except Exception:
                pass

            # 2) BeSoccer (nécessite clé)
            if BESOCCER_KEY:
                try:
                    data = self._besoccer(team_a, team_b, years)
                    if data:
                        return data, "BeSoccer (API)"
                except Exception:
                    pass

            # 3) FootyStats (nécessite clé)
            if FOOTYSTATS_KEY:
                try:
                    data = self._footystats(team_a, team_b, years)
                    if data:
                        return data, "FootyStats (API)"
                except Exception:
                    pass

        # 4) Fallback simulation
        return self._simulate(team_a, team_b, years), "Simulation (scraping indisponible)"

    def _besoccer(self, team_a, team_b, years):
        # Endpoint à adapter selon votre compte BeSoccer
        url = "https://apiclient.besoccerapps.com/scripts/api/api.php"
        params = {"key": BESOCCER_KEY, "req": "matchs", "format": "json"}
        r = requests.get(url, params=params, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return None
        # Logique de filtrage à compléter selon la réponse réelle
        return None

    def _footystats(self, team_a, team_b, years):
        url = "https://api.footystats.org/team-stats"
        params = {"team_name": team_a}
        headers = dict(HEADERS)
        headers["X-API-KEY"] = FOOTYSTATS_KEY
        r = requests.get(url, params=params, headers=headers, timeout=10)
        if r.status_code != 200:
            return None
        return None

    def _simulate(self, team_a, team_b, years):
        seed = sum(ord(c) for c in (team_a + team_b)) % (2 ** 32)
        random.seed(seed)
        num_matches = years * 8
        data = []
        base_date = datetime.now() - timedelta(days=years * 365)

        for i in range(num_matches):
            form_a = 1.0 + 0.3 * math.sin(i / 3)
            form_b = 0.9 + 0.2 * math.cos(i / 4)
            lambda_a = max(0.3, 1.4 * form_a)
            lambda_b = max(0.3, 1.1 * form_b)
            goals_a = self._poisson_random(lambda_a)
            goals_b = self._poisson_random(lambda_b)
            weather = random.choice(['clear', 'rain', 'windy', 'cold', 'hot'])
            match_date = base_date + timedelta(days=i * 45)
            data.append({
                "date": match_date, "team_a": team_a, "team_b": team_b,
                "score_a": goals_a, "score_b": goals_b, "weather": weather,
                "stats_a": {
                    "passes": random.randint(300, 650),
                    "corners": random.randint(2, 10),
                    "shots_on_target": random.randint(2, 9),
                    "shots_off_target": random.randint(4, 12),
                    "yellow_cards": random.randint(0, 5),
                    "fouls": random.randint(8, 22),
                },
                "stats_b": {
                    "passes": random.randint(250, 600),
                    "corners": random.randint(1, 9),
                    "shots_on_target": random.randint(1, 8),
                    "shots_off_target": random.randint(3, 11),
                    "yellow_cards": random.randint(0, 5),
                    "fouls": random.randint(8, 22),
                },
            })
        return data

    @staticmethod
    def _poisson_random(lam):
        L = math.exp(-lam)
        k = 0
        p = 1.0
        while True:
            k += 1
            p *= random.random()
            if p <= L:
                return k - 1


# ============================================================
# 3. FEATURE ENGINEERING (momentum, météo, stats, scores répétitifs)
# ============================================================

class FeatureEngineer:
    def __init__(self, decay_factor=0.9):
        self.decay_factor = decay_factor

    def compute_momentum(self, historical_data, team):
        team_matches = [m for m in historical_data
                        if m["team_a"] == team or m["team_b"] == team]
        team_matches.sort(key=lambda x: x["date"], reverse=True)
        if not team_matches:
            return 1.0
        wsum = 0.0
        wtotal = 0.0
        for i, m in enumerate(team_matches[:10]):
            gd = (m["score_a"] - m["score_b"]) if m["team_a"] == team \
                 else (m["score_b"] - m["score_a"])
            w = self.decay_factor ** i
            wsum += gd * w
            wtotal += w
        if wtotal == 0:
            return 1.0
        raw = wsum / wtotal
        return max(0.5, min(1.5, 1.0 + raw * 0.1))

    def compute_weather_impact(self, weather):
        return {"clear": 1.0, "rain": 0.92, "windy": 0.95,
                "cold": 0.97, "hot": 0.96}.get(weather, 1.0)

    def aggregate_stats(self, historical_data, team):
        matches = [m for m in historical_data
                   if m["team_a"] == team or m["team_b"] == team]
        if not matches:
            return {k: 0 for k in ("passes", "corners", "shots_on_target",
                                   "shots_off_target", "yellow_cards", "fouls")}
        stats = [m["stats_a"] if m["team_a"] == team else m["stats_b"] for m in matches]
        n = len(stats)
        return {k: sum(s.get(k, 0) for s in stats) / n for k in
                ("passes", "corners", "shots_on_target",
                 "shots_off_target", "yellow_cards", "fouls")}

    def average_goals(self, historical_data, team):
        goals = []
        for m in historical_data:
            if m["team_a"] == team:
                goals.append(m["score_a"])
            elif m["team_b"] == team:
                goals.append(m["score_b"])
        return sum(goals) / len(goals) if goals else 0.0

    def repeated_scores(self, historical_data, top_n=5):
        """Relève les scores les plus répétitifs dans l'historique."""
        scores = [(m["score_a"], m["score_b"]) for m in historical_data]
        return Counter(scores).most_common(top_n)


# ============================================================
# 4. DIXON-COLES
# ============================================================

class DixonColesPredictor:
    def __init__(self):
        self.team_params = {}
        self.rho = -0.05
        self.home_advantage = 1.2
        self.max_goals = 6

    def _tau(self, x, y, lh, la, rho):
        if x == 0 and y == 0: return 1 - lh * la * rho
        if x == 0 and y == 1: return 1 + lh * rho
        if x == 1 and y == 0: return 1 + la * rho
        if x == 1 and y == 1: return 1 - rho
        return 1.0

    def fit(self, historical_data, team_a, team_b):
        ga, gb = [], []
        for m in historical_data:
            if m["team_a"] == team_a:
                ga.append(m["score_a"]); gb.append(m["score_b"])
            elif m["team_b"] == team_a:
                ga.append(m["score_b"]); gb.append(m["score_a"])
        avg_a = sum(ga) / len(ga) if ga else 1.2
        avg_b = sum(gb) / len(gb) if gb else 1.2
        self.team_params[team_a] = {"attack": max(0.5, avg_a),
                                    "defense": 1.0 / max(0.5, avg_b)}
        self.team_params[team_b] = {"attack": max(0.5, avg_b),
                                    "defense": 1.0 / max(0.5, avg_a)}
        return self

    def predict_score_matrix(self, team_a, team_b, momentum_a=1.0,
                             momentum_b=1.0, weather_impact=1.0):
        pa = self.team_params.get(team_a, {"attack": 1.2, "defense": 1.0})
        pb = self.team_params.get(team_b, {"attack": 1.2, "defense": 1.0})
        la = max(0.3, min(3.5, pa["attack"] * pb["defense"] *
                          self.home_advantage * momentum_a * weather_impact))
        lb = max(0.3, min(3.5, pb["attack"] * pa["defense"] *
                          momentum_b * weather_impact))
        matrix = []
        for i in range(self.max_goals + 1):
            row = []
            for j in range(self.max_goals + 1):
                p = (math.exp(-la) * (la ** i) / math.factorial(i) *
                     math.exp(-lb) * (lb ** j) / math.factorial(j) *
                     self._tau(i, j, la, lb, self.rho))
                row.append(p)
            matrix.append(row)
        total = sum(sum(r) for r in matrix)
        if total > 0:
            matrix = [[p / total for p in r] for r in matrix]
        return matrix, la, lb

    def get_top_scores(self, matrix, top_n=12):
        scores = []
        for i in range(len(matrix)):
            for j in range(len(matrix[i])):
                p = matrix[i][j] * 100
                if p > 0.3:
                    scores.append(((i, j), p))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_n]

    def get_outcomes(self, matrix):
        aw = d = bw = 0
        for i in range(len(matrix)):
            for j in range(len(matrix[i])):
                if i > j: aw += matrix[i][j]
                elif i == j: d += matrix[i][j]
                else: bw += matrix[i][j]
        return {"A": aw * 100, "N": d * 100, "B": bw * 100}


# ============================================================
# 5. INTERFACE STREAMLIT
# ============================================================

st.set_page_config(page_title="Prédicteur de score exact", page_icon="⚽")

st.title("⚽ Prédicteur de score exact")
st.caption("Dixon-Coles + Momentum + Météo + Scores répétitifs + Scraping")

# --- SAISIE MANUELLE DES ÉQUIPES (aucune valeur pré-remplie) ---
col1, col2 = st.columns(2)
with col1:
    team_a = st.text_input("Nom de l'Équipe A (domicile)", placeholder="Ex: Thaïlande")
with col2:
    team_b = st.text_input("Nom de l'Équipe B (extérieur)", placeholder="Ex: France")

col3, col4 = st.columns(2)
with col3:
    years = st.selectbox("Période d'historique (années)", [1, 2, 3, 5], index=2)
with col4:
    weather = st.selectbox(
        "Météo du match",
        ["clear", "rain", "windy", "cold", "hot"],
        format_func=lambda x: {
            "clear": "Dégagé", "rain": "Pluie", "windy": "Venteux",
            "cold": "Froid", "hot": "Chaud"
        }[x]
    )

enable_scraping = st.checkbox(
    "Tenter le scraping réel (Sofascore / BeSoccer / FootyStats)",
    value=True,
    help="Si le scraping échoue, une simulation prend automatiquement le relais."
)

# --- BOUTON ---
if st.button("🔮 Prédire le score", type="primary"):
    team_a = team_a.strip()
    team_b = team_b.strip()

    if not team_a or not team_b:
        st.warning("Veuillez saisir les noms des deux équipes.")
    elif team_a.lower() == team_b.lower():
        st.warning("Les deux équipes doivent être différentes.")
    else:
        with st.spinner("Collecte des données et calcul en cours..."):
            collector = DataCollector(enable_scraping=enable_scraping)
            data, source = collector.get_historical_matches(team_a, team_b, years)

            engineer = FeatureEngineer()
            mom_a = engineer.compute_momentum(data, team_a)
            mom_b = engineer.compute_momentum(data, team_b)
            weather_impact = engineer.compute_weather_impact(weather)
            avg_goals_a = engineer.average_goals(data, team_a)
            avg_goals_b = engineer.average_goals(data, team_b)
            stats_a = engineer.aggregate_stats(data, team_a)
            stats_b = engineer.aggregate_stats(data, team_b)
            repeated = engineer.repeated_scores(data, top_n=5)

            predictor = DixonColesPredictor()
            predictor.fit(data, team_a, team_b)
            matrix, la, lb = predictor.predict_score_matrix(
                team_a, team_b,
                momentum_a=mom_a, momentum_b=mom_b,
                weather_impact=weather_impact
            )
            top_scores = predictor.get_top_scores(matrix, 12)
            outcomes = predictor.get_outcomes(matrix)

        # --- AFFICHAGE ---
        st.success(f"Source des données : **{source}**")
        st.write(f"Matchs analysés sur {years} an(s) : **{len(data)}**")

        st.subheader(f"📊 Statistiques moyennes : {team_a} vs {team_b}")

        def fmt(label, va, vb):
            st.markdown(f"**{label}** — {team_a} : `{va:.1f}` | {team_b} : `{vb:.1f}`")

        fmt("Passes par match", stats_a["passes"], stats_b["passes"])
        fmt("Corners par match", stats_a["corners"], stats_b["corners"])
        fmt("Tirs cadrés", stats_a["shots_on_target"], stats_b["shots_on_target"])
        fmt("Tirs non cadrés", stats_a["shots_off_target"], stats_b["shots_off_target"])
        fmt("Cartons jaunes", stats_a["yellow_cards"], stats_b["yellow_cards"])
        fmt("Fautes", stats_a["fouls"], stats_b["fouls"])
        fmt("Moyenne de buts marqués", avg_goals_a, avg_goals_b)
        fmt("Momentum (forme récente)", mom_a, mom_b)

        st.info(f"Impact météo ({weather}) : **{weather_impact:.3f}**")

        # --- SCORES RÉPÉTITIFS ---
        st.subheader("🔁 Scores les plus répétitifs dans l'historique")
        if repeated:
            for (sa, sb), count in repeated:
                st.write(f"- **{sa}-{sb}** : observé {count} fois")
        else:
            st.write("Aucun score répétitif détecté.")

        # --- ESPÉRANCES ---
        st.subheader("⚽ Espérances de buts")
        st.write(f"- {team_a} : **{la:.2f}**")
        st.write(f"- {team_b} : **{lb:.2f}**")

        # --- TOP SCORES ---
        st.subheader("🎯 Propositions de scores exacts")
        for score, prob in top_scores:
            st.write(f"- **{score[0]}-{score[1]}** : {prob:.2f}%")

        if top_scores:
            best, best_p = top_scores[0]
            st.success(f"⭐ Score le plus probable : **{team_a} {best[0]}-{best[1]} {team_b}** ({best_p:.2f}%)")

        # --- 1X2 ---
        st.subheader("📈 Probabilités 1X2")
        st.write(f"- Victoire {team_a} : **{outcomes['A']:.2f}%**")
        st.write(f"- Match nul : **{outcomes['N']:.2f}%**")
        st.write(f"- Victoire {team_b} : **{outcomes['B']:.2f}%**")

        # --- DÉTAIL PAR MATCH (expander) ---
        with st.expander("Voir le détail des matchs analysés"):
            for m in data[:15]:
                st.write(
                    f"{m['date'].strftime('%Y-%m-%d')} — "
                    f"{team_a} {m['score_a']}-{m['score_b']} {team_b} | "
                    f"météo: {m['weather']} | source: {m.get('source', 'simulation')}"
                )
