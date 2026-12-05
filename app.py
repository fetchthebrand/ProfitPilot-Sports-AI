
import streamlit as st
import sqlite3
import requests
import pandas as pd
import plotly.express as px
from datetime import datetime, timezone
from urllib.parse import quote

# =====================================================
# PROFITPILOT SPORTS AI
# Research dashboard + paper betting tracker
# NO sportsbook connections or real-money betting
# =====================================================

st.set_page_config(
    page_title="ProfitPilot Sports AI",
    page_icon="🏆",
    layout="wide"
)

DB = "profitpilot_sports.db"
API_BASE = "https://api.the-odds-api.com/v4"

SPORTS = {
    "NFL": "americanfootball_nfl",
    "College football": "americanfootball_ncaaf",
    "NBA": "basketball_nba",
    "College basketball": "basketball_ncaab",
    "MLB": "baseball_mlb",
    "NHL": "icehockey_nhl",
    "Soccer - English Premier League": "soccer_epl",
    "Soccer - MLS": "soccer_usa_mls",
    "Soccer - UEFA Champions League": "soccer_uefa_champs_league",
    "Tennis - ATP": "tennis_atp",
    "Tennis - WTA": "tennis_wta",
}

FEATURED_MARKETS = {
    "Moneyline": "h2h",
    "Spread": "spreads",
    "Over / Under": "totals",
}

PROP_MARKETS = [
    "player_points",
    "player_rebounds",
    "player_assists",
    "player_threes",
    "player_blocks",
    "player_steals",
    "player_pass_yds",
    "player_pass_tds",
    "player_rush_yds",
    "player_receptions",
    "player_reception_yds",
    "player_anytime_td",
    "batter_hits",
    "batter_total_bases",
    "batter_home_runs",
    "pitcher_strikeouts",
    "player_shots_on_goal",
]


# =====================================================
# DATABASE
# =====================================================

def db_setup():
    with sqlite3.connect(DB) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS paper_bets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT,
                sport TEXT,
                event TEXT,
                bet_type TEXT,
                selection TEXT,
                odds_american INTEGER,
                stake REAL,
                potential_profit REAL,
                status TEXT DEFAULT 'OPEN',
                result TEXT,
                actual_profit REAL
            )
        """)


def db_connection():
    return sqlite3.connect(DB)


db_setup()


# =====================================================
# ODDS AND BETTING CALCULATIONS
# =====================================================

def american_to_decimal(odds):
    odds = int(odds)

    if odds > 0:
        return 1 + odds / 100

    if odds < 0:
        return 1 + 100 / abs(odds)

    raise ValueError("Odds cannot be zero.")


def implied_probability(odds):
    decimal = american_to_decimal(odds)
    return 100 / decimal


def potential_profit(stake, odds):
    return stake * (american_to_decimal(odds) - 1)


def fair_probability_from_two_sides(odds_a, odds_b):
    p1 = implied_probability(odds_a)
    p2 = implied_probability(odds_b)
    total = p1 + p2

    if total == 0:
        return None

    return p1 / total * 100


# =====================================================
# ODDS API
# =====================================================

def api_get(path, api_key, params=None):
    params = params or {}
    params["apiKey"] = api_key

    response = requests.get(
        API_BASE + path,
        params=params,
        timeout=20
    )

    if response.status_code != 200:
        try:
            message = response.json().get("message", response.text)
        except Exception:
            message = response.text

        raise RuntimeError(
            f"API error {response.status_code}: {message}"
        )

    return response.json(), response.headers


def fetch_odds(api_key, sport_key, market):
    return api_get(
        f"/sports/{sport_key}/odds",
        api_key,
        {
            "regions": "us",
            "markets": market,
            "oddsFormat": "american",
            "dateFormat": "iso",
        }
    )


def fetch_scores(api_key, sport_key):
    return api_get(
        f"/sports/{sport_key}/scores",
        api_key,
        {"daysFrom": 1}
    )


def fetch_event_props(api_key, sport_key, event_id, market):
    return api_get(
        f"/sports/{sport_key}/events/{event_id}/odds",
        api_key,
        {
            "regions": "us",
            "markets": market,
            "oddsFormat": "american",
            "dateFormat": "iso",
        }
    )


def flatten_odds(events):
    rows = []

    for event in events:
        matchup = (
            f"{event.get('away_team', 'Away')} "
            f"@ {event.get('home_team', 'Home')}"
        )

        for bookmaker in event.get("bookmakers", []):
            for market in bookmaker.get("markets", []):
                for outcome in market.get("outcomes", []):
                    rows.append({
                        "Event": matchup,
                        "Start": event.get("commence_time", ""),
                        "Bookmaker": bookmaker.get("title", ""),
                        "Market": market.get("key", ""),
                        "Selection": outcome.get("name", ""),
                        "Line": outcome.get("point", ""),
                        "Odds": outcome.get("price", ""),
                        "Last updated": market.get("last_update", ""),
                    })

    return pd.DataFrame(rows)


# =====================================================
# PAPER BET TRACKER
# =====================================================

def save_bet(
    sport, event, bet_type, selection,
    odds, stake
):
    odds = int(odds)
    stake = float(stake)

    if odds == 0:
        raise ValueError("American odds cannot be zero.")

    if stake <= 0:
        raise ValueError("Stake must be greater than zero.")

    profit = potential_profit(stake, odds)

    with db_connection() as con:
        con.execute("""
            INSERT INTO paper_bets (
                created_at, sport, event, bet_type,
                selection, odds_american, stake,
                potential_profit, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
        """, (
            datetime.now(timezone.utc).isoformat(),
            sport,
            event,
            bet_type,
            selection,
            odds,
            stake,
            profit
        ))


def get_bets():
    with db_connection() as con:
        return pd.read_sql_query(
            "SELECT * FROM paper_bets ORDER BY id DESC",
            con
        )


def settle_bet(bet_id, result):
    with db_connection() as con:
        row = con.execute("""
            SELECT stake, odds_american
            FROM paper_bets
            WHERE id=? AND status='OPEN'
        """, (bet_id,)).fetchone()

        if not row:
            return

        stake, odds = row

        if result == "WIN":
            actual = potential_profit(stake, odds)
        elif result == "LOSS":
            actual = -stake
        else:
            actual = 0.0

        con.execute("""
            UPDATE paper_bets
            SET status='SETTLED',
                result=?,
                actual_profit=?
            WHERE id=?
        """, (result, actual, bet_id))


# =====================================================
# HEADER
# =====================================================

st.title("🏆 ProfitPilot Sports AI")
st.subheader("Sports Research & Paper Betting Dashboard")

st.warning(
    "PAPER TRACKING ONLY. This app does not place bets, "
    "connect to sportsbook accounts, or move money."
)

st.caption(
    "Statistics and odds are informational. "
    "Data availability and update speed depend on the provider."
)


# =====================================================
# API CONNECTION
# =====================================================

with st.sidebar:
    st.header("Data connection")

    api_key = st.text_input(
        "The Odds API key",
        type="password",
        help="Get a key from theoddsapi.com. "
             "It is used only for read-only data requests."
    )

    st.caption(
        "Leave blank to use manual odds entry and paper tracking."
    )

    st.divider()

    st.header("Research settings")

    selected_sport = st.selectbox(
        "Choose sport",
        list(SPORTS.keys())
    )

    selected_market = st.selectbox(
        "Odds market",
        ["Moneyline", "Spread", "Over / Under"]
    )

    sport_key = SPORTS[selected_sport]
    market_key = FEATURED_MARKETS[selected_market]

    refresh = st.button(
        "Refresh live data",
        use_container_width=True
    )


# =====================================================
# TABS
# =====================================================

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "Games & Odds",
    "Player Props",
    "Bet Analyzer",
    "Parlay Calculator",
    "Paper Bet Tracker"
])


# =====================================================
# TAB 1 - GAMES AND ODDS
# =====================================================

with tab1:
    st.header("Games, Matchups & Odds")

    if api_key:
        if st.button("Load games and odds"):
            try:
                events, headers = fetch_odds(
                    api_key,
                    sport_key,
                    market_key
                )

                st.session_state["sports_events"] = events
                st.session_state["sports_odds"] = flatten_odds(events)
                st.session_state["sports_quota"] = {
                    "used": headers.get("x-requests-used", "Unknown"),
                    "remaining": headers.get("x-requests-remaining", "Unknown"),
                }

            except Exception as e:
                st.error(str(e))

        if "sports_odds" in st.session_state:
            odds_df = st.session_state["sports_odds"]

            if not odds_df.empty:
                st.dataframe(
                    odds_df,
                    use_container_width=True,
                    hide_index=True
                )

                quota = st.session_state.get("sports_quota", {})
                st.caption(
                    f"API requests used: {quota.get('used')} | "
                    f"Remaining: {quota.get('remaining')}"
                )
            else:
                st.info("No odds are currently available for this sport and market.")

        if st.button("Load live and recent scores"):
            try:
                scores, headers = fetch_scores(api_key, sport_key)
                st.session_state["sports_scores"] = scores
            except Exception as e:
                st.error(str(e))

        if "sports_scores" in st.session_state:
            score_rows = []

            for game in st.session_state["sports_scores"]:
                score_rows.append({
                    "Event": (
                        f"{game.get('away_team')} @ "
                        f"{game.get('home_team')}"
                    ),
                    "Start": game.get("commence_time"),
                    "Completed": game.get("completed"),
                    "Scores": str(game.get("scores", "Not available")),
                })

            if score_rows:
                st.subheader("Scores")
                st.dataframe(
                    pd.DataFrame(score_rows),
                    use_container_width=True,
                    hide_index=True
                )
            else:
                st.info("No score data returned.")

    else:
        st.info(
            "Connect an API key in the sidebar to load live odds and scores."
        )

    st.caption(
        "The provider may not have active odds for every sport or event."
    )


# =====================================================
# TAB 2 - PLAYER PROPS
# =====================================================

with tab2:
    st.header("Player Prop Research")

    st.write(
        "Player props are available only for selected events, "
        "sports, bookmakers, and API plans."
    )

    if api_key:
        prop_market = st.selectbox(
            "Player prop market",
            PROP_MARKETS
        )

        event_id = st.text_input(
            "Event ID",
            help="Use an event ID from the provider's event data."
        )

        if st.button("Search player prop odds"):
            if not event_id.strip():
                st.warning("Enter an event ID.")
            else:
                try:
                    prop_data, headers = fetch_event_props(
                        api_key,
                        sport_key,
                        event_id.strip(),
                        prop_market
                    )

                    prop_df = flatten_odds([prop_data])

                    if not prop_df.empty:
                        st.dataframe(
                            prop_df,
                            use_container_width=True,
                            hide_index=True
                        )
                    else:
                        st.info(
                            "No player prop odds returned. "
                            "This market may not be offered for this event."
                        )

                except Exception as e:
                    st.error(str(e))
    else:
        st.info("Connect your API key to search supported player props.")

    st.caption(
        "A missing prop market does not mean a player has no projection; "
        "it means the connected odds feed did not return that market."
    )


# =====================================================
# TAB 3 - BET ANALYZER
# =====================================================

with tab3:
    st.header("Bet Analyzer")

    st.write(
        "Compare your estimated probability with the probability "
        "implied by the odds. Your estimate must come from your own "
        "research; the app does not invent a prediction."
    )

    col1, col2 = st.columns(2)

    with col1:
        offered_odds = st.number_input(
            "American odds",
            value=110,
            min_value=-10000,
            max_value=10000,
            step=5
        )

        stake = st.number_input(
            "Paper stake ($)",
            min_value=0.01,
            value=5.00,
            step=1.00
        )

    with col2:
        estimated_probability = st.slider(
            "Your estimated chance of winning (%)",
            min_value=1,
            max_value=99,
            value=50
        )

        st.metric(
            "Odds-implied probability",
            f"{implied_probability(offered_odds):.2f}%"
        )

    decimal_odds = american_to_decimal(offered_odds)
    estimated_profit = potential_profit(stake, offered_odds)

    expected_value = (
        (estimated_probability / 100) * estimated_profit
        - (1 - estimated_probability / 100) * stake
    )

    st.divider()

    a, b, c = st.columns(3)

    a.metric("Decimal odds", f"{decimal_odds:.3f}")
    b.metric("Potential profit", f"${estimated_profit:.2f}")
    c.metric("Estimated expected value", f"${expected_value:+.2f}")

    if estimated_probability / 100 > implied_probability(offered_odds) / 100:
        st.success(
            "Your estimate is above the break-even probability. "
            "This is only as reliable as your estimate."
        )
    else:
        st.warning(
            "Your estimate does not exceed the odds-implied probability."
        )

    st.caption(
        "Expected value is a mathematical estimate, not a prediction "
        "of the result. It excludes taxes, limits, and other costs."
    )


# =====================================================
# TAB 4 - PARLAY CALCULATOR
# =====================================================

with tab4:
    st.header("Parlay Calculator")

    st.write(
        "Enter the combined American odds shown by your sportsbook, "
        "or calculate a simple parlay from individual selections."
    )

    number_of_legs = st.number_input(
        "Number of legs",
        min_value=2,
        max_value=12,
        value=3,
        step=1
    )

    leg_odds = []

    for i in range(int(number_of_legs)):
        value = st.number_input(
            f"Leg {i + 1} American odds",
            value=-110,
            step=5,
            key=f"parlay_leg_{i}"
        )
        leg_odds.append(int(value))

    parlay_stake = st.number_input(
        "Parlay paper stake ($)",
        min_value=0.01,
        value=5.00,
        step=1.00,
        key="parlay_stake"
    )

    if st.button("Calculate parlay"):
        combined_decimal = 1.0

        for odds in leg_odds:
            combined_decimal *= american_to_decimal(odds)

        combined_profit = parlay_stake * (combined_decimal - 1)

        st.metric(
            "Combined decimal odds",
            f"{combined_decimal:.3f}"
        )

        st.metric(
            "Potential parlay profit",
            f"${combined_profit:.2f}"
        )

        st.metric(
            "Total potential payout",
            f"${parlay_stake + combined_profit:.2f}"
        )

        st.caption(
            "This assumes independent legs. Correlated legs can make "
            "this calculation inaccurate; use the sportsbook's actual "
            "combined price when available."
        )


# =====================================================
# TAB 5 - PAPER BET TRACKER
# =====================================================

with tab5:
    st.header("Paper Bet Tracker")

    st.subheader("Record a simulated bet")

    with st.form("new_paper_bet"):
        sport = st.selectbox(
            "Sport",
            list(SPORTS.keys()),
            key="paper_sport"
        )

        event = st.text_input(
            "Game or event",
            placeholder="Example: Team A vs Team B"
        )

        bet_type = st.selectbox(
            "Bet type",
            [
                "Moneyline",
                "Player prop",
                "Over / Under",
                "Parlay",
                "Spread"
            ]
        )

        selection = st.text_input(
            "Your selection",
            placeholder="Example: Team A ML or Player over 24.5 points"
        )

        odds = st.number_input(
            "American odds",
            value=-110,
            step=5
        )

        paper_stake = st.number_input(
            "Paper stake ($)",
            min_value=0.01,
            value=5.00,
            step=1.00
        )

        submitted = st.form_submit_button(
            "Save paper bet"
        )

        if submitted:
            try:
                if not event.strip() or not selection.strip():
                    st.error("Enter the event and selection.")
                else:
                    save_bet(
                        sport,
                        event,
                        bet_type,
                        selection,
                        odds,
                        paper_stake
                    )
                    st.success("Paper bet saved.")
            except Exception as e:
                st.error(str(e))

    st.divider()
    st.subheader("Open and settled bets")

    bets = get_bets()

    if not bets.empty:
        st.dataframe(
            bets,
            use_container_width=True,
            hide_index=True
        )

        open_bets = bets[bets["status"] == "OPEN"]

        if not open_bets.empty:
            st.subheader("Settle a paper bet")

            selected_id = st.selectbox(
                "Choose bet ID",
                open_bets["id"].tolist()
            )

            result = st.selectbox(
                "Result",
                ["WIN", "LOSS", "PUSH"]
            )

            if st.button("Settle selected paper bet"):
                settle_bet(int(selected_id), result)
                st.success("Paper bet settled.")
                st.rerun()

        settled = bets[bets["status"] == "SETTLED"]

        if not settled.empty:
            wins = len(settled[settled["result"] == "WIN"])
            losses = len(settled[settled["result"] == "LOSS"])
            total_profit = settled["actual_profit"].sum()

            total = wins + losses
            win_rate = wins / total * 100 if total else 0

            a, b, c = st.columns(3)

            a.metric("Wins", wins)
            b.metric("Losses", losses)
            c.metric("Win rate", f"{win_rate:.1f}%")

            st.metric(
                "Paper net profit / loss",
                f"${total_profit:+.2f}"
            )

            chart_data = settled.sort_values("id").copy()
            chart_data["Cumulative P/L"] = (
                chart_data["actual_profit"].cumsum()
            )

            fig = px.line(
                chart_data,
                x="id",
                y="Cumulative P/L",
                markers=True,
                title="Paper Betting Performance"
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

    else:
        st.info("No paper bets have been recorded yet.")


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.caption(
    "ProfitPilot Sports AI | Research and paper tracking only | "
    "No automatic real-money bets | No guaranteed results"
)
