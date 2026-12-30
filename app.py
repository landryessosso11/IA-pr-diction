import streamlit as st
from advanced_predictor import advanced_predict

st.set_page_config(page_title="Prédicteur de score exact", page_icon="⚽")
st.title("⚽ Prédicteur de score exact")
st.caption("Dixon-Coles + Negative Binomial + cotes bookmakers + effectifs + momentum")

with st.expander("ℹ️ Fonctionnement"):
    st.write(
        "Le script récupère les matchs des 3 dernières années via Sofascore "
        "(toutes compétitions, pas seulement les face-à-face), analyse les effectifs, "
        "le momentum, la météo, et utilise les côtes bookmakers (manuelles ou via The Odds API) "
        "pour calibrer les espérances de buts. En cas d'échec, une simulation prend le relais."
    )

col1, col2 = st.columns(2)
with col1:
    team_a = st.text_input("Équipe A (domicile)", "Thaïlande")
with col2:
    team_b = st.text_input("Équipe B (extérieur)", "France")

col3, col4 = st.columns(2)
with col3:
    years = st.selectbox("Années d'historique", [1, 2, 3, 5], index=2)
with col4:
    weather = st.selectbox(
        "Météo",
        ["clear", "rain", "windy", "cold", "hot"],
        format_func=lambda x: {
            "clear": "Dégagé", "rain": "Pluie", "windy": "Venteux",
            "cold": "Froid", "hot": "Chaud"
        }[x]
    )

enable_scraping = st.checkbox("Activer la collecte réelle (Sofascore)", value=True)

with st.expander("🎲 Côtes bookmakers (optionnel — prioritaire sur l'API)"):
    st.write("Laissez à 0 pour utiliser l'API automatique ou les statistiques.")
    c1, c2, c3 = st.columns(3)
    odds_home = c1.number_input("Victoire A (1)", min_value=0.0, value=0.0, step=0.01)
    odds_draw = c2.number_input("Nul (X)", min_value=0.0, value=0.0, step=0.01)
    odds_away = c3.number_input("Victoire B (2)", min_value=0.0, value=0.0, step=0.01)
    c4, c5 = st.columns(2)
    odds_over = c4.number_input("Over 2.5", min_value=0.0, value=0.0, step=0.01)
    odds_under = c5.number_input("Under 2.5", min_value=0.0, value=0.0, step=0.01)

if st.button("Prédire le score"):
    if not team_a.strip() or not team_b.strip():
        st.warning("Veuillez saisir les noms des deux équipes.")
    elif team_a.strip().lower() == team_b.strip().lower():
        st.warning("Les deux équipes doivent être différentes.")
    else:
        manual_odds = None
        if odds_home > 1 and odds_draw > 1 and odds_away > 1:
            manual_odds = {
                "home": odds_home,
                "draw": odds_draw,
                "away": odds_away,
                "over25": odds_over if odds_over > 1 else None,
                "under25": odds_under if odds_under > 1 else None,
            }

        odds_key = ""
        sport_key = "soccer_epl"
        try:
            odds_key = st.secrets.get("ODDS_API_KEY", "")
            sport_key = st.secrets.get("ODDS_SPORT_KEY", "soccer_epl")
        except Exception:
            pass

        with st.spinner("Collecte, analyse des effectifs et calcul en cours..."):
            result = advanced_predict(
                team_a.strip(), team_b.strip(),
                years=years, weather=weather,
                odds_api_key=odds_key, sport_key=sport_key,
                manual_odds=manual_odds,
                enable_scraping=enable_scraping
            )

        if result["used_simulation"]:
            st.info("Données réelles indisponibles : utilisation d'une simulation de secours.")
        else:
            st.success(f"{result['n_matches']} matchs analysés (3 dernières années, toutes compétitions).")

        st.subheader(f"📊 {team_a} vs {team_b}")

        st.markdown("**Indicateurs**")
        mom_a, mom_b = result["momentum"]
        la, lb = result["lambdas"]
        st.write(f"- Momentum {team_a} : **{mom_a:.3f}**")
        st.write(f"- Momentum {team_b} : **{mom_b:.3f}**")
        st.write(f"- Impact météo : **{result['weather_impact']:.3f}**")
        st.write(f"- Espérance de buts : **{team_a} {la:.2f}** | **{team_b} {lb:.2f}**")
        st.write(f"- Source des λ : **{result['source_lambda']}**")
        if result["odds"]:
            o = result["odds"]
            st.write(f"- Côtes utilisées ({result['odds_source']}) : 1={o['home']:.2f} | X={o['draw']:.2f} | 2={o['away']:.2f}")

        st.markdown("**Statistiques moyennes par match**")
        sa = result["team_stats"]["A"]
        sb = result["team_stats"]["B"]
        if sa or sb:
            table = {}
            for name, stats in [(team_a, sa), (team_b, sb)]:
                if stats:
                    table[name] = {
                        "Passes": round(stats["passes"], 1),
                        "Corners": round(stats["corners"], 1),
                        "Tirs cadrés": round(stats["shots_on_target"], 1),
                        "Tirs non cadrés": round(stats["shots_off_target"], 1),
                        "Cartons jaunes": round(stats["yellow_cards"], 1),
                        "Fautes": round(stats["fouls"], 1),
                    }
                else:
                    table[name] = {"Info": "Stats non disponibles"}
            st.table(table)
        else:
            st.write("Statistiques détaillées non disponibles pour cet échantillon.")

        st.markdown("**Joueurs clés (top buteurs/passeurs/note)**")
        for label, squad in [(team_a, result["squads"]["A"]), (team_b, result["squads"]["B"])]:
            st.write(f"*{label}* — facteur attaque x{squad['attack']:.2f}, défense x{squad['defense']:.2f}")
            if squad["top"]:
                for p in squad["top"]:
                    st.write(f"  - {p['name']} : {p['goals']} buts, {p['assists']} passes déc., note {p['rating']}")
            else:
                st.write("  - Données joueurs non disponibles")

        st.markdown(f"**Scores les plus répétitifs ({result['h2h_label']})**")
        for score, count in result["repeated_scores"]:
            st.write(f"- **{score[0]}-{score[1]}** : {count} fois")

        st.subheader("🎯 Propositions de scores exacts")
        for (i, j), prob in result["top_scores"]:
            st.write(f"- **{i}-{j}** : {prob:.2f}%")

        if result["top_scores"]:
            (bi, bj), bp = result["top_scores"][0]
            st.success(f"⭐ Score le plus probable : {team_a} {bi}-{bj} {team_b} ({bp:.2f}%)")

        st.subheader("📈 Probabilités 1X2")
        o = result["outcomes"]
        st.write(f"- Victoire {team_a} : **{o['A']:.2f}%**")
        st.write(f"- Match nul : **{o['N']:.2f}%**")
        st.write(f"- Victoire {team_b} : **{o['B']:.2f}%**")
