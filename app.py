import streamlit as st
import math
from collections import Counter

st.set_page_config(page_title="Prédicteur score exact", page_icon="⚽")
st.title("⚽ Prédicteur de score exact")
st.caption("Dixon-Coles + momentum + cotes bookmakers (saisie manuelle)")

# ============================================================
# OUTILS MATHÉMATIQUES
# ============================================================
def poisson_pmf(k, lam):
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam) * (lam ** k) / math.factorial(k)

def dc_tau(x, y, la, lb, rho=-0.05):
    if x == 0 and y == 0:
        return 1 - la * lb * rho
    if x == 0 and y == 1:
        return 1 + la * rho
    if x == 1 and y == 0:
        return 1 + lb * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0

def parse_scores(text):
    """Parse des scores type '2-1, 1-0, 0-2' ou '2 1; 1 0'."""
    text = text.replace(";", ",").replace("\n", ",")
    parts = [p.strip() for p in text.split(",") if p.strip()]
    out = []
    for p in parts:
        p = p.replace(":", "-").replace(" ", "-")
        nums = [x for x in p.split("-") if x.strip().isdigit()]
        if len(nums) >= 2:
            out.append((int(nums[0]), int(nums[1])))
    return out

def calibrate_from_odds(odds_home, odds_draw, odds_away,
                        odds_over=None, odds_under=None):
    """Trouve (lambda_A, lambda_B) qui reproduisent les probabilités implicites."""
    ph, pd, pa = 1/odds_home, 1/odds_draw, 1/odds_away
    tot = ph + pd + pa
    ph, pd, pa = ph/tot, pd/tot, pa/tot

    p_over = None
    if odds_over and odds_under and odds_over > 1 and odds_under > 1:
        po, pu = 1/odds_over, 1/odds_under
        p_over = po / (po + pu)

    best = None
    vals = [0.3 + 0.1 * i for i in range(23)]  # 0.3 à 2.5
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
            err = (a_win-ph)**2 + (draw-pd)**2 + (b_win-pa)**2
            if p_over is not None:
                pov = sum(poisson_pmf(i,la)*poisson_pmf(j,lb)
                          for i in range(6) for j in range(6) if i+j > 2) / s
                err += (pov - p_over)**2
            if best is None or err < best[0]:
                best = (err, la, lb)
    return best[1], best[2] if best else (1.35, 1.35)

def compute_model(scores, decay=0.85):
    """Calcule attaque/défense, momentum et lambda à partir des scores saisis."""
    if not scores:
        return {
            "lambda_a": 1.35, "lambda_b": 1.35,
            "att_a": 1.0, "def_a": 1.0,
            "att_b": 1.0, "def_b": 1.0,
            "mom_a": 1.0, "mom_b": 1.0,
            "avg_a": 1.35, "avg_b": 1.35,
            "used_default": True
        }

    # Les scores sont donnés dans l'ordre chronologique (ancien -> récent)
    n = len(scores)
    weights = [decay ** (n - 1 - i) for i in range(n)]
    wsum = sum(weights)

    ga = sum(s[0] * w for s, w in zip(scores, weights)) / wsum
    gb = sum(s[1] * w for s, w in zip(scores, weights)) / wsum

    # Momentum : différence de buts pondérée
    gd_a = sum((s[0] - s[1]) * w for s, w in zip(scores, weights)) / wsum
    mom_a = 1.0 + max(-0.15, min(0.15, gd_a * 0.05))
    mom_b = 1.0 - max(-0.15, min(0.15, gd_a * 0.05))

    mu = 1.35  # moyenne de buts par équipe
    att_a = max(0.5, min(1.8, ga / mu))
    def_b = max(0.5, min(1.8, ga / mu))
    att_b = max(0.5, min(1.8, gb / mu))
    def_a = max(0.5, min(1.8, gb / mu))

    lam_a = max(0.3, min(2.5, mu * att_a * def_b * 1.08 * mom_a))
    lam_b = max(0.3, min(2.5, mu * att_b * def_a * mom_b))

    return {
        "lambda_a": lam_a, "lambda_b": lam_b,
        "att_a": att_a, "def_a": def_a,
        "att_b": att_b, "def_b": def_b,
        "mom_a": mom_a, "mom_b": mom_b,
        "avg_a": ga, "avg_b": gb,
        "used_default": False
    }

def build_matrix(lam_a, lam_b, max_goals=6):
    mat = []
    for i in range(max_goals + 1):
        row = []
        for j in range(max_goals + 1):
            p = poisson_pmf(i, lam_a) * poisson_pmf(j, lam_b)
            p *= dc_tau(i, j, lam_a, lam_b)
            row.append(p)
        mat.append(row)
    tot = sum(sum(r) for r in mat)
    return [[p / tot for p in r] for r in mat] if tot > 0 else mat

# ============================================================
# INTERFACE
# ============================================================
st.markdown("### 1. Équipes")
col1, col2 = st.columns(2)
with col1:
    team_a = st.text_input("Équipe A (domicile)", "Thaïlande")
with col2:
    team_b = st.text_input("Équipe B (extérieur)", "France")

st.markdown("### 2. Historique des scores (du plus ancien au plus récent)")
st.caption("Format : `2-1, 1-0, 0-2, 2-2`. Les scores récents comptent davantage (momentum).")
scores_input = st.text_area(
    "Scores passés (A-B)",
    value="0-2, 1-3, 0-1, 1-2, 0-0, 2-1, 1-1",
    height=80
)

st.markdown("### 3. Cotes bookmakers (optionnel, prioritaire)")
st.caption("Si tu remplis les cotes 1 / X / 2, elles calibrent directement les espérances de buts.")
c1, c2, c3 = st.columns(3)
odds_1 = c1.number_input("Victoire A (1)", min_value=0.0, value=0.0, step=0.01)
odds_X = c2.number_input("Nul (X)", min_value=0.0, value=0.0, step=0.01)
odds_2 = c3.number_input("Victoire B (2)", min_value=0.0, value=0.0, step=0.01)
c4, c5 = st.columns(2)
odds_over = c4.number_input("Over 2.5", min_value=0.0, value=0.0, step=0.01)
odds_under = c5.number_input("Under 2.5", min_value=0.0, value=0.0, step=0.01)

if st.button("Prédire le score"):
    if not team_a.strip() or not team_b.strip():
        st.warning("Saisis les noms des deux équipes.")
        st.stop()
    if team_a.strip().lower() == team_b.strip().lower():
        st.warning("Les deux équipes doivent être différentes.")
        st.stop()

    scores = parse_scores(scores_input)
    model = compute_model(scores)

    lam_a, lam_b = model["lambda_a"], model["lambda_b"]
    source_lambda = "Modèle statistique (scores + momentum)"

    if odds_1 > 1 and odds_X > 1 and odds_2 > 1:
        la, lb = calibrate_from_odds(odds_1, odds_X, odds_2,
                                     odds_over if odds_over > 1 else None,
                                     odds_under if odds_under > 1 else None)
        lam_a, lam_b = max(0.3, min(2.5, la)), max(0.3, min(2.5, lb))
        source_lambda = "Cotes bookmakers (1X2/Over-Under)"

    matrix = build_matrix(lam_a, lam_b)

    st.subheader(f"📊 {team_a} vs {team_b}")
    st.write(f"- Matchs analysés : **{len(scores) if scores else 0}**")
    st.write(f"- Source des λ : **{source_lambda}**")
    st.write(f"- Momentum {team_a} : **{model['mom_a']:.3f}** | {team_b} : **{model['mom_b']:.3f}**")
    st.write(f"- Attaque/Défense {team_a} : **{model['att_a']:.2f} / {model['def_a']:.2f}**")
    st.write(f"- Attaque/Défense {team_b} : **{model['att_b']:.2f} / {model['def_b']:.2f}**")
    st.write(f"- Espérance de buts : **{team_a} {lam_a:.2f}** | **{team_b} {lam_b:.2f}**")

    if not scores and source_lambda.startswith("Modèle"):
        st.info("Aucun score saisi : utilisation d'une base neutre λ = 1.35.")

    # Top scores
    scores_list = []
    for i in range(len(matrix)):
        for j in range(len(matrix[i])):
            p = matrix[i][j] * 100
            if p > 0.2:
                scores_list.append(((i, j), p))
    scores_list.sort(key=lambda x: x[1], reverse=True)

    st.subheader("🎯 Propositions de scores exacts")
    for (i, j), p in scores_list[:12]:
        st.write(f"- **{i}-{j}** : {p:.2f}%")

    if scores_list:
        (bi, bj), bp = scores_list[0]
        st.success(f"⭐ Score le plus probable : {team_a} {bi}-{bj} {team_b} ({bp:.2f}%)")

    a_win = sum(matrix[i][j] for i in range(7) for j in range(7) if i > j) * 100
    draw = sum(matrix[i][i] for i in range(7)) * 100
    b_win = 100 - a_win - draw

    st.subheader("📈 Probabilités 1X2")
    st.write(f"- Victoire {team_a} : **{a_win:.2f}%**")
    st.write(f"- Match nul : **{draw:.2f}%**")
    st.write(f"- Victoire {team_b} : **{b_win:.2f}%**")

    if scores:
        rep = Counter(scores).most_common(5)
        st.subheader("🔁 Scores les plus répétitifs")
        for (sa, sb_), c in rep:
            st.write(f"- {sa}-{sb_} : {c} fois")
