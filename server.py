"""
HR Probability App — Backend API
Fetches from MLB Stats API + Baseball Savant.
Deploy to Railway or run locally.
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import requests, time, os, json

app = Flask(__name__)
CORS(app)

MLB   = "https://statsapi.mlb.com/api/v1"
UA    = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
CACHE = {}
TTL   = 1800  # 30 min

PARK = {
    "ARI":1.00,"ATL":1.04,"BAL":1.07,"BOS":1.06,"CHC":1.02,"CWS":0.98,
    "CIN":1.13,"CLE":0.99,"COL":1.18,"DET":0.98,"HOU":1.01,"KCR":0.99,
    "LAA":1.00,"LAD":1.00,"MIA":0.94,"MIL":1.05,"MIN":0.97,"NYM":1.00,
    "NYY":1.10,"OAK":0.97,"PHI":1.08,"PIT":0.96,"SDP":0.95,"SFG":0.96,
    "SEA":0.95,"STL":0.99,"TBR":0.99,"TEX":1.03,"TOR":0.99,"WSN":0.98,
}

TEAM_IDS = {
    109:"ARI",144:"ATL",110:"BAL",111:"BOS",112:"CHC",145:"CWS",
    113:"CIN",114:"CLE",115:"COL",116:"DET",117:"HOU",118:"KCR",
    108:"LAA",119:"LAD",146:"MIA",158:"MIL",142:"MIN",121:"NYM",
    147:"NYY",133:"OAK",143:"PHI",134:"PIT",135:"SDP",137:"SFG",
    136:"SEA",138:"STL",139:"TBR",140:"TEX",141:"TOR",120:"WSN",
}

LG = {
    "ISO":0.152,"FB":0.36,"HRFB":0.121,"Barrel":0.077,"HH":0.368,
    "SP_HR9":1.33,"SP_HRFB":0.121,"SP_GB":0.432,
}

SEASON = 2026


def cget(k):
    if k in CACHE:
        v, ts = CACHE[k]
        if time.time() - ts < TTL:
            return v
    return None

def cset(k, v):
    CACHE[k] = (v, time.time())

def mlb(path, params=None):
    for i in range(3):
        try:
            r = requests.get(MLB + path, params=params, headers=UA, timeout=12)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if i == 2: raise
            time.sleep(0.5)

def savant_batter(pid, season):
    try:
        import csv
        from io import StringIO
        url = (f"https://baseballsavant.mlb.com/leaderboard/expected_statistics"
               f"?type=batter&year={season}&position=&team=&min=10&csv=true")
        r = requests.get(url, headers=UA, timeout=12)
        r.raise_for_status()
        for row in csv.DictReader(StringIO(r.text)):
            if str(row.get("player_id","")).strip() == str(pid):
                b = float(row.get("barrel_batted_rate", 0))
                h = float(row.get("hard_hit_percent", 0))
                if b > 0:
                    return round(b/100,4), round(h/100,4)
    except Exception:
        pass
    return None, None

def savant_pitcher(pid, season):
    try:
        import csv
        from io import StringIO
        url = (f"https://baseballsavant.mlb.com/leaderboard/expected_statistics"
               f"?type=pitcher&year={season}&position=&team=&min=5&csv=true")
        r = requests.get(url, headers=UA, timeout=12)
        r.raise_for_status()
        for row in csv.DictReader(StringIO(r.text)):
            if str(row.get("player_id","")).strip() == str(pid):
                b = float(row.get("barrel_batted_rate", 0))
                if b > 0:
                    return round(b/100,4)
    except Exception:
        pass
    return None


@app.route("/health")
def health():
    key_set = bool(os.environ.get("ANTHROPIC_API_KEY",""))
    return jsonify({"status":"ok","season":SEASON,"anthropic_key_set": key_set})


@app.route("/clear-cache")
def clear_cache():
    CACHE.clear()
    return jsonify({"status":"cache cleared"})


@app.route("/search")
def search():
    name = request.args.get("name","").strip()
    if not name:
        return jsonify({"error":"name required"}), 400
    k = f"search:{name.lower()}"
    cached = cget(k)
    if cached: return jsonify({"results":cached})
    try:
        data = mlb("/people/search", {"names":name,"sportId":1})
        people = data.get("people",[])
        if not people:
            data = mlb("/people/search", {"names":name.split()[-1],"sportId":1})
            people = data.get("people",[])
        active = [p for p in people if p.get("active",False)] or people
        results = [{"id":p["id"],"name":p["fullName"],
                    "position":p.get("primaryPosition",{}).get("abbreviation","?"),
                    "team":p.get("currentTeam",{}).get("name","")} for p in active[:8]]
        cset(k, results)
        return jsonify({"results":results})
    except Exception as e:
        return jsonify({"error":str(e)}), 404


@app.route("/batter/<int:pid>")
def batter(pid):
    k = f"bat:{pid}:{SEASON}"
    cached = cget(k)
    if cached: return jsonify(cached)
    season = SEASON
    for yr in [season, season-1]:
        try:
            data = mlb(f"/people/{pid}/stats",
                       {"stats":"season","group":"hitting","season":yr,"gameType":"R"})
            splits = [s for sg in data.get("stats",[]) for s in sg.get("splits",[])]
            if splits:
                season = yr
                break
        except Exception:
            continue
    if not splits:
        return jsonify({"error":"No batting stats found"}), 404

    s    = splits[0]["stat"]
    pa   = int(s.get("plateAppearances",0))
    hr   = int(s.get("homeRuns",0))
    ab   = int(s.get("atBats",1))
    hits = int(s.get("hits",0))
    d    = int(s.get("doubles",0))
    t    = int(s.get("triples",0))
    bb_s = int(s.get("baseOnBalls",0))
    sb   = int(s.get("stolenBases",0))
    avg  = round(float(s.get("avg","0") or 0), 3)
    obp  = round(float(s.get("obp","0") or 0), 3)
    slg_v= round(float(s.get("slg","0") or 0), 3)
    ops  = round(float(s.get("ops","0") or 0), 3)
    k_s  = int(s.get("strikeOuts",0))

    calc_avg = hits/ab if ab>0 else 0.248
    calc_slg = (hits-d-t-hr+2*d+3*t+4*hr)/ab if ab>0 else 0.400
    iso  = max(0.0, round((slg_v or calc_slg) - (avg or calc_avg), 3))

    barrel_pct = round(min(0.25,max(0.02, iso*0.38)), 4)
    hh_pct     = round(min(0.60,max(0.25, 0.30+iso*0.55)), 4)
    fb_pct     = round(min(0.55,max(0.20, 0.33+(iso-0.152)*0.20)), 4)
    hrfb_pct   = round(min(0.40, hr/max(1,pa*fb_pct)), 4)

    sv_bar, sv_hh = savant_batter(pid, season)
    if sv_bar: barrel_pct, hh_pct = sv_bar, sv_hh

    result = {
        "PA":pa,"HR":hr,"AVG":avg or round(calc_avg,3),
        "OBP":obp,"SLG":slg_v or round(calc_slg,3),"OPS":ops,
        "ISO":iso,"BB":bb_s,"K":k_s,"SB":sb,
        "FB_pct":fb_pct,"HR_FB_pct":hrfb_pct,
        "Barrel_pct":barrel_pct,"HardHit_pct":hh_pct,
        "small_sample":pa<50,"season_used":season,
        "savant_data": sv_bar is not None,
    }
    cset(k, result)
    return jsonify(result)


@app.route("/pitcher/<int:pid>")
def pitcher(pid):
    k = f"pit:{pid}:{SEASON}"
    cached = cget(k)
    if cached: return jsonify(cached)
    splits = []
    season = SEASON
    for yr in [season, season-1]:
        try:
            data = mlb(f"/people/{pid}/stats",
                       {"stats":"season","group":"pitching","season":yr,"gameType":"R"})
            splits = [s for sg in data.get("stats",[]) for s in sg.get("splits",[])]
            if splits:
                season = yr
                break
        except Exception:
            continue
    if not splits:
        return jsonify({"error":"No pitching stats found"}), 404

    s     = splits[0]["stat"]
    ip    = float(s.get("inningsPitched",1))
    hr    = int(s.get("homeRuns",0))
    bb    = int(s.get("baseOnBalls",0))
    ks    = int(s.get("strikeOuts",0))
    er    = int(s.get("earnedRuns",0))
    era   = round(float(s.get("era","0") or 0), 2)
    whip  = round(float(s.get("whip","0") or 0), 2)
    go_ao = float(s.get("groundOutsToAirouts",1.0) or 1.0)
    games = int(s.get("gamesPitched",0))

    gb_pct     = round(go_ao/(1+go_ao), 4)
    hrfb_pct   = round(min(0.35, hr/max(1,ip*(1-gb_pct)*3)), 4)
    fip        = max(1.5,min(7.5,round((13*hr+3*bb-2*ks)/ip+3.10,2) if ip>0 else 4.00))
    barrel_pct = round(min(0.20, hrfb_pct*0.65), 4)

    pinfo = mlb(f"/people/{pid}")
    hand  = pinfo.get("people",[{}])[0].get("pitchHand",{}).get("code","R")

    sv_bar = savant_pitcher(pid, season)
    if sv_bar: barrel_pct = sv_bar

    result = {
        "G":games,"IP":ip,"HR":hr,"BB":bb,"K":ks,"ERA":era,"WHIP":whip,
        "HR_FB_pct":hrfb_pct,"GB_pct":gb_pct,"FIP":fip,
        "Hand":hand,"Barrel_pct":barrel_pct,
        "small_sample":ip<20,"season_used":season,
        "savant_data": sv_bar is not None,
    }
    cset(k, result)
    return jsonify(result)


@app.route("/bullpen/<team>")
def bullpen(team):
    team = team.upper()
    k = f"bp:{team}:{SEASON}"
    cached = cget(k)
    if cached: return jsonify(cached)

    team_id = next((tid for tid,abbr in TEAM_IDS.items() if abbr==team), None)
    result  = None
    if team_id:
        try:
            data = mlb(f"/teams/{team_id}/stats",
                       {"stats":"season","group":"pitching","season":SEASON,"gameType":"R"})
            splits = [s for sg in data.get("stats",[]) for s in sg.get("splits",[])]
            if splits:
                s     = splits[0]["stat"]
                ip    = float(s.get("inningsPitched",1))
                hr    = int(s.get("homeRuns",0))
                go_ao = float(s.get("groundOutsToAirouts",1.0) or 1.0)
                hr9   = round(hr/ip*9,2)
                gb    = round(go_ao/(1+go_ao),4)
                hrfb  = round(min(0.30,hr/max(1,ip*(1-gb)*3)),4)
                result = {"HR9":hr9,"HR_FB":hrfb,"GB_pct":gb,"live":True}
        except Exception:
            pass

    if not result:
        p = PARK.get(team,1.00)
        result = {
            "HR9":  round(LG["SP_HR9"]*p,2),
            "HR_FB":round(LG["SP_HRFB"]*p,4),
            "GB_pct":round(LG["SP_GB"]/p,4),
            "live": False,
        }
    cset(k, result)
    return jsonify(result)


@app.route("/park/<team>")
def park_factor(team):
    t = team.upper()
    return jsonify({"team":t,"park_factor":PARK.get(t,1.00)})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n⚾  HR Backend running on port {port}\n")
    app.run(host="0.0.0.0", port=port, debug=False)


# ═══════════════════════════════════════════════════════════════
# NHL ROUTES
# ═══════════════════════════════════════════════════════════════

NHL      = "https://api-web.nhle.com/v1"
NHL_STATS= "https://api.nhle.com/stats/rest/en"

from datetime import date as _date

def _get_nhl_season_ids():
    today = _date.today()
    y = today.year
    if today.month >= 10:
        current = y * 10000 + (y + 1)
        prior   = (y - 1) * 10000 + y
    else:
        current = (y - 1) * 10000 + y
        prior   = (y - 2) * 10000 + (y - 1)
    return current, prior

def _get_nfl_season():
    today = _date.today()
    return today.year if today.month >= 9 else today.year - 1

NHL_SEASON_2526, NHL_SEASON_2425 = _get_nhl_season_ids()
NHL_SEASON_2627 = NHL_SEASON_2526
NFL_SEASON_2025 = _get_nfl_season()
NFL_SEASON_2026 = NFL_SEASON_2025

NHL_TEAMS = {
    "ANA":"Anaheim Ducks","ARI":"Utah Hockey Club","BOS":"Boston Bruins",
    "BUF":"Buffalo Sabres","CGY":"Calgary Flames","CAR":"Carolina Hurricanes",
    "CHI":"Chicago Blackhawks","COL":"Colorado Avalanche","CBJ":"Columbus Blue Jackets",
    "DAL":"Dallas Stars","DET":"Detroit Red Wings","EDM":"Edmonton Oilers",
    "FLA":"Florida Panthers","LAK":"Los Angeles Kings","MIN":"Minnesota Wild",
    "MTL":"Montreal Canadiens","NSH":"Nashville Predators","NJD":"New Jersey Devils",
    "NYI":"New York Islanders","NYR":"New York Rangers","OTT":"Ottawa Senators",
    "PHI":"Philadelphia Flyers","PIT":"Pittsburgh Penguins","SEA":"Seattle Kraken",
    "SJS":"San Jose Sharks","STL":"St. Louis Blues","TBL":"Tampa Bay Lightning",
    "TOR":"Toronto Maple Leafs","VAN":"Vancouver Canucks","VGK":"Vegas Golden Knights",
    "WSH":"Washington Capitals","WPG":"Winnipeg Jets",
}


def nhl_get(url, params=None):
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=12)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if i == 2: raise
            time.sleep(0.5)


def get_nhl_season():
    """Return current/most recent NHL season code."""
    try:
        data = nhl_get(f"{NHL}/standings/now")
        return NHL_SEASON_2627
    except Exception:
        return NHL_SEASON_2526


def search_nhl_player(name):
    """Search NHL Stats API for a player by name."""
    ck = f"nhl_search:{name.lower()}"
    cached = cget(ck)
    if cached: return cached
    try:
        parts = name.strip().split()
        # For the last name, try both as-typed and title-cased
        # This handles names like MacKinnon, O'Reilly, etc.
        raw_last   = parts[-1] if parts else name
        raw_first  = parts[0]  if len(parts) > 1 else ""
        # Generate name variants to try
        last_variants  = list(dict.fromkeys([raw_last, raw_last.title(), raw_last.capitalize()]))
        first_variants = list(dict.fromkeys([raw_first, raw_first.title()])) if raw_first else [""]

        results = []
        skater_url = "https://api.nhle.com/stats/rest/en/skater/summary"
        goalie_url = "https://api.nhle.com/stats/rest/en/goalie/summary"

        def try_search(exp):
            found = []
            try:
                d = nhl_get(skater_url, {"limit":8,"start":0,"sort":"points","dir":"desc","cayenneExp":exp})
                for p in (d.get("data") or [])[:8]:
                    pid = p.get("playerId")
                    if not pid: continue
                    found.append({"id":int(pid),"name":p.get("skaterFullName","").strip(),"position":p.get("positionCode",""),"team":p.get("teamAbbrevs","")})
            except Exception: pass
            if not found:
                try:
                    d = nhl_get(goalie_url, {"limit":8,"start":0,"sort":"wins","dir":"desc","cayenneExp":exp})
                    for p in (d.get("data") or [])[:8]:
                        pid = p.get("playerId")
                        if not pid: continue
                        found.append({"id":int(pid),"name":p.get("goalieFullName","").strip(),"position":"G","team":p.get("teamAbbrevs","")})
                except Exception: pass
            return found

        for season_id in [NHL_SEASON_2526, NHL_SEASON_2425]:
            if results: break
            for last in last_variants:
                if results: break
                exps = []
                for fv in first_variants:
                    if fv:
                        exps.append(f'lastName="{last}" and firstName="{fv}" and seasonId={season_id} and gameTypeId=2')
                exps.append(f'lastName="{last}" and seasonId={season_id} and gameTypeId=2')
                for exp in exps:
                    results = try_search(exp)
                    if results: break

        if not results:
            raise ValueError(f"No NHL player found for '{name}'. Enter last name only (e.g. McDavid, Hellebuyck).")

        cset(ck, results)
        return results
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"NHL player search failed: {e}")


def get_skater_stats(pid, season=None):
    """Pull skater stats from NHL Stats API — blends 2024-25 and 2025-26."""
    ck = f"nhl_skater_blend:{pid}"
    cached = cget(ck)
    if cached: return cached

    def fetch_season(sid):
        try:
            data = nhl_get("https://api.nhle.com/stats/rest/en/skater/summary", {
                "limit": 1, "start": 0,
                "cayenneExp": f"playerId={pid} and seasonId={sid} and gameTypeId=2"
            })
            rows = data.get("data", [])
            if not rows: return None
            s = rows[0]
            gp = int(s.get("gamesPlayed", 0))
            if gp == 0: return None
            goals  = int(s.get("goals", 0))
            assists= int(s.get("assists", 0))
            shots  = int(s.get("shots", 0))
            ppg    = int(s.get("ppGoals", 0))
            ppp    = int(s.get("ppPoints", 0))
            toi    = s.get("timeOnIcePerGame", "0:00")
            plus_m = int(s.get("plusMinus", 0))
            return {"gp":gp,"goals":goals,"assists":assists,"shots":shots,
                    "ppg":ppg,"ppp":ppp,"toi":toi,"plus_m":plus_m}
        except Exception:
            return None

    s1 = fetch_season(NHL_SEASON_2526)  # 2025-26 (current)
    s2 = fetch_season(NHL_SEASON_2425)  # 2024-25 (prior)

    if not s1 and not s2:
        raise ValueError(f"No NHL skater stats found for player {pid}")

    # Blend: 60% current season, 40% prior season
    # If only one season available, use it fully
    if s1 and s2:
        w1, w2 = 0.60, 0.40
        gp      = s1["gp"]
        goals   = round(s1["goals"]*w1 + s2["goals"]/s2["gp"]*s1["gp"]*w2)
        assists = round(s1["assists"]*w1 + s2["assists"]/s2["gp"]*s1["gp"]*w2)
        shots   = round(s1["shots"]*w1 + s2["shots"]/s2["gp"]*s1["gp"]*w2)
        ppg     = round(s1["ppg"]*w1 + s2["ppg"]/s2["gp"]*s1["gp"]*w2)
        ppp     = round(s1["ppp"]*w1 + s2["ppp"]/s2["gp"]*s1["gp"]*w2)
        toi     = s1["toi"]
        plus_m  = round(s1["plus_m"]*w1 + s2["plus_m"]*w2)
        seasons = "2024-25 + 2025-26"
    elif s1:
        gp,goals,assists,shots,ppg,ppp,toi,plus_m = (
            s1["gp"],s1["goals"],s1["assists"],s1["shots"],
            s1["ppg"],s1["ppp"],s1["toi"],s1["plus_m"])
        seasons = "2025-26"
    else:
        gp,goals,assists,shots,ppg,ppp,toi,plus_m = (
            s2["gp"],s2["goals"],s2["assists"],s2["shots"],
            s2["ppg"],s2["ppp"],s2["toi"],s2["plus_m"])
        seasons = "2024-25"

    result = {
        "GP": gp, "G": goals, "A": assists, "PTS": goals+assists,
        "S": shots,
        "S_pct": round(goals/shots*100,1) if shots>0 else 0,
        "PPG": ppg, "PPP": ppp,
        "GPG": round(goals/gp,4) if gp>0 else 0,
        "SPG": round(shots/gp,2) if gp>0 else 0,
        "PPGPG": round(ppg/gp,3) if gp>0 else 0,
        "TOI": toi, "plusMinus": plus_m,
        "small_sample": gp < 10,
        "seasons": seasons,
        "season_used": NHL_SEASON_2526,
    }
    cset(ck, result)
    return result


def get_goalie_stats(pid, season=None):
    """Pull goalie stats from NHL Stats API — blends 2024-25 and 2025-26."""
    ck = f"nhl_goalie_blend:{pid}"
    cached = cget(ck)
    if cached: return cached

    def fetch_goalie_season(sid):
        try:
            data = nhl_get("https://api.nhle.com/stats/rest/en/goalie/summary", {
                "limit": 1, "start": 0,
                "cayenneExp": f"playerId={pid} and seasonId={sid} and gameTypeId=2"
            })
            rows = data.get("data", [])
            if not rows: return None
            s  = rows[0]
            gp = int(s.get("gamesPlayed", 0))
            if gp == 0: return None
            return {
                "gp":   gp,
                "wins": int(s.get("wins", 0)),
                "gaa":  round(float(s.get("goalsAgainstAverage", 0) or 0), 2),
                "sv":   round(float(s.get("savePct", 0) or 0), 3),
                "sa":   int(s.get("shotsAgainst", 0)),
                "ga":   int(s.get("goalsAgainst", 0)),
                "so":   int(s.get("shutouts", 0)),
            }
        except Exception:
            return None

    s1 = fetch_goalie_season(NHL_SEASON_2526)
    s2 = fetch_goalie_season(NHL_SEASON_2425)

    if not s1 and not s2:
        raise ValueError(f"No NHL goalie stats found for player {pid}")

    if s1 and s2:
        # Weighted average: 60% current, 40% prior
        w1, w2 = 0.60, 0.40
        gp   = s1["gp"]
        gaa  = round(s1["gaa"]*w1 + s2["gaa"]*w2, 2)
        sv   = round(s1["sv"]*w1  + s2["sv"]*w2,  3)
        sa   = round(s1["sa"]*w1  + s2["sa"]/s2["gp"]*s1["gp"]*w2)
        ga   = round(s1["ga"]*w1  + s2["ga"]/s2["gp"]*s1["gp"]*w2)
        wins = s1["wins"]
        so   = s1["so"]
        seasons = "2024-25 + 2025-26"
    elif s1:
        gp,wins,gaa,sv,sa,ga,so = s1["gp"],s1["wins"],s1["gaa"],s1["sv"],s1["sa"],s1["ga"],s1["so"]
        seasons = "2025-26"
    else:
        gp,wins,gaa,sv,sa,ga,so = s2["gp"],s2["wins"],s2["gaa"],s2["sv"],s2["sa"],s2["ga"],s2["so"]
        seasons = "2024-25"

    result = {
        "GP": gp, "W": wins, "GAA": gaa, "SV_PCT": sv,
        "SA": sa, "GA": ga, "SO": so,
        "SAPG": round(sa/gp,1) if gp>0 else 0,
        "small_sample": gp < 5,
        "seasons": seasons,
    }
    cset(ck, result)
    return result


def get_team_defense(team_abbr, season=None):
    """Pull team defense stats using NHL Stats API with Claude AI fallback."""
    ck = f"nhl_team_def:{team_abbr}"
    cached = cget(ck)
    if cached: return cached

    # Try NHL Stats API standings first
    try:
        data = nhl_get(f"{NHL}/standings/now")
        standings = data.get("standings", [])
        team = next((t for t in standings
                     if t.get("teamAbbrev",{}).get("default","") == team_abbr), None)
        if team:
            gp   = int(team.get("gamesPlayed", 1))
            ga   = int(team.get("goalAgainst", 0))
            gf   = int(team.get("goalFor", 0))
            if gp > 0 and ga > 0:
                gapg = round(ga/gp, 2)
                result = {"GP": gp, "GA": ga, "GF": gf, "GAPG": gapg, "live": True}
                cset(ck, result)
                return result
    except Exception:
        pass

    # Fallback: use Claude AI with team-specific context
    try:
        nhl_teams_full = {
            "ANA":"Anaheim Ducks","UTA":"Utah Hockey Club","BOS":"Boston Bruins",
            "BUF":"Buffalo Sabres","CGY":"Calgary Flames","CAR":"Carolina Hurricanes",
            "CHI":"Chicago Blackhawks","COL":"Colorado Avalanche","CBJ":"Columbus Blue Jackets",
            "DAL":"Dallas Stars","DET":"Detroit Red Wings","EDM":"Edmonton Oilers",
            "FLA":"Florida Panthers","LAK":"Los Angeles Kings","MIN":"Minnesota Wild",
            "MTL":"Montreal Canadiens","NSH":"Nashville Predators","NJD":"New Jersey Devils",
            "NYI":"New York Islanders","NYR":"New York Rangers","OTT":"Ottawa Senators",
            "PHI":"Philadelphia Flyers","PIT":"Pittsburgh Penguins","SEA":"Seattle Kraken",
            "SJS":"San Jose Sharks","STL":"St. Louis Blues","TBL":"Tampa Bay Lightning",
            "TOR":"Toronto Maple Leafs","VAN":"Vancouver Canucks","VGK":"Vegas Golden Knights",
            "WSH":"Washington Capitals","WPG":"Winnipeg Jets",
        }
        team_name = nhl_teams_full.get(team_abbr, team_abbr)
        d = claude_stats(
            f'Return the actual 2024-25 NHL season goals against stats for the {team_name} ({team_abbr}). '
            f'These must be real stats unique to this team, not league averages. '
            f'Context: elite defenses (FLA, CAR, DAL) allow ~2.5-2.7 goals/game, '
            f'average teams allow ~2.8-3.1 goals/game, poor defenses (SJS, ANA, CHI) allow ~3.3-3.8 goals/game. '
            f'JSON keys: GP(int 82), GA(int total goals against), '
            f'GAPG(float goals against per game for {team_name} specifically), '
            f'GF(int total goals for), live(bool false). '
            f'Return only real 2024-25 stats for {team_name}.'
        )
        cset(ck, d)
        return d
    except Exception:
        # Last resort: position-based estimate
        return {"GAPG": 3.0, "GA": 246, "GF": 246, "GP": 82, "live": False}


@app.route("/nhl/search")
def nhl_search():
    name = request.args.get("name","").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    try:
        results = search_nhl_player(name)
        return jsonify({"results": results})
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nhl/skater/<int:pid>")
def nhl_skater(pid):
    try:
        data = get_skater_stats(pid)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nhl/goalie/<int:pid>")
def nhl_goalie(pid):
    try:
        data = get_goalie_stats(pid)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nhl/team/<team>")
def nhl_team(team):
    try:
        data = get_team_defense(team.upper())
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nhl/teams")
def nhl_teams():
    return jsonify(NHL_TEAMS)


# ═══════════════════════════════════════════════════════════════
# NFL ROUTES
# ═══════════════════════════════════════════════════════════════

NFL_BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
NFL_CDN  = "https://site.web.api.espn.com/apis/common/v3/sports/football/nfl"


NFL_TEAMS_MAP = {
    "ARI":"Arizona Cardinals","ATL":"Atlanta Falcons","BAL":"Baltimore Ravens",
    "BUF":"Buffalo Bills","CAR":"Carolina Panthers","CHI":"Chicago Bears",
    "CIN":"Cincinnati Bengals","CLE":"Cleveland Browns","DAL":"Dallas Cowboys",
    "DEN":"Denver Broncos","DET":"Detroit Lions","GB":"Green Bay Packers",
    "HOU":"Houston Texans","IND":"Indianapolis Colts","JAX":"Jacksonville Jaguars",
    "KC":"Kansas City Chiefs","LAC":"Los Angeles Chargers","LAR":"Los Angeles Rams",
    "LV":"Las Vegas Raiders","MIA":"Miami Dolphins","MIN":"Minnesota Vikings",
    "NE":"New England Patriots","NO":"New Orleans Saints","NYG":"New York Giants",
    "NYJ":"New York Jets","PHI":"Philadelphia Eagles","PIT":"Pittsburgh Steelers",
    "SEA":"Seattle Seahawks","SF":"San Francisco 49ers","TB":"Tampa Bay Buccaneers",
    "TEN":"Tennessee Titans","WSH":"Washington Commanders",
}

# League average baselines (2024 season)
NFL_LG = {
    "RB_TDPG": 0.45,   # TDs per game for feature RB
    "WR_TDPG": 0.22,   # TDs per game for WR1
    "TE_TDPG": 0.18,   # TDs per game for TE1
    "DEF_TDPG": 2.40,  # TDs allowed per game by average defense
    "DEF_RZTD": 0.52,  # Red zone TD% allowed
}


def nfl_get(url, params=None):
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=12)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            if i == 2: raise
            time.sleep(0.5)


def search_nfl_player(name):
    ck = f"nfl_search:{name.lower()}"
    cached = cget(ck)
    if cached: return cached
    try:
        # ESPN search API
        data = nfl_get("https://site.api.espn.com/apis/search/v2",
                       {"query": name, "sport": "football",
                        "league": "nfl", "limit": 10})
        raw = [h for h in data.get("results", []) if h.get("type") == "athlete"]

        if not raw:
            raise ValueError(f"No NFL player found for '{name}'. Check spelling (First Last).")

        results = []
        NON_SKILL = {"QB","K","P","LS","CB","S","LB","DE","DT","OT","OG","C","NT","DL","OL","DB","ILB","OLB","SS","FS"}

        for r in raw[:6]:
            pid = r.get("id","")
            pname = r.get("displayName","") or r.get("name","")
            pos, team = "", ""
            try:
                ath  = nfl_get(f"{NFL_BASE}/athletes/{pid}")
                a    = ath.get("athlete", {})
                pos  = a.get("position",{}).get("abbreviation","") if isinstance(a.get("position"),dict) else ""
                team = a.get("team",{}).get("abbreviation","")     if isinstance(a.get("team"),dict)     else ""
                pname= a.get("fullName","") or pname
            except Exception:
                pass
            # Skip known non-skill positions
            if pos.upper() in NON_SKILL:
                continue
            results.append({"id": pid, "name": pname, "position": pos, "team": team})

        # If filtering removed everything, return top 3 unfiltered
        if not results:
            for r in raw[:3]:
                results.append({"id": r.get("id",""),
                                 "name": r.get("displayName","") or r.get("name",""),
                                 "position": "", "team": ""})

        cset(ck, results)
        return results
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"NFL player search failed: {e}")



# ═══════════════════════════════════════════════════════════════
# NFL ROUTES — Claude AI powered (ESPN blocks server requests)
# ═══════════════════════════════════════════════════════════════


NFL_LG = {
    "RB_TDPG": 0.45, "WR_TDPG": 0.22, "TE_TDPG": 0.18,
    "DEF_TDPG": 2.20, "DEF_PTS": 22.5,
}

NFL_TEAMS_MAP = {
    "ARI":"Arizona Cardinals","ATL":"Atlanta Falcons","BAL":"Baltimore Ravens",
    "BUF":"Buffalo Bills","CAR":"Carolina Panthers","CHI":"Chicago Bears",
    "CIN":"Cincinnati Bengals","CLE":"Cleveland Browns","DAL":"Dallas Cowboys",
    "DEN":"Denver Broncos","DET":"Detroit Lions","GB":"Green Bay Packers",
    "HOU":"Houston Texans","IND":"Indianapolis Colts","JAX":"Jacksonville Jaguars",
    "KC":"Kansas City Chiefs","LAC":"Los Angeles Chargers","LAR":"Los Angeles Rams",
    "LV":"Las Vegas Raiders","MIA":"Miami Dolphins","MIN":"Minnesota Vikings",
    "NE":"New England Patriots","NO":"New Orleans Saints","NYG":"New York Giants",
    "NYJ":"New York Jets","PHI":"Philadelphia Eagles","PIT":"Pittsburgh Steelers",
    "SEA":"Seattle Seahawks","SF":"San Francisco 49ers","TB":"Tampa Bay Buccaneers",
    "TEN":"Tennessee Titans","WSH":"Washington Commanders",
}


def claude_stats(prompt):
    """Call Claude API for player stats. Returns parsed JSON dict."""
    api_key = os.environ.get("ANTHROPIC_API_KEY","")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY not set in environment variables")
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": "claude-haiku-4-5-20251001", "max_tokens": 600,
              "system": "Return ONLY valid JSON, no markdown, no explanation.",
              "messages": [{"role": "user", "content": prompt}]},
        timeout=15
    )
    data = r.json()
    if "error" in data:
        err = data.get("error", {})
        raise ValueError(f"Anthropic API error: {err.get('type','')} — {err.get('message','')}")
    if "content" in data and isinstance(data["content"], list):
        txt = data["content"][0].get("text","")
    elif "content" in data and isinstance(data["content"], str):
        txt = data["content"]
    else:
        raise ValueError(f"Unexpected API response: {data}")
    txt = txt.replace("```json","").replace("```","").strip()
    return json.loads(txt)


# ── NFL data: nflverse weekly player stats (real, current-season) ──
import csv, io, threading
_NFLV = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{y}.csv"
_NFL_CACHE = {}
_NFL_LOCK = threading.Lock()
_NFL_KEEP = ["player_id","player_display_name","position","season","week","team","opponent_team",
             "carries","rushing_yards","rushing_tds","targets","receptions","receiving_yards",
             "receiving_tds","passing_yards","fg_made","pat_made"]

def _nfl_rows(year):
    """Regular-season rows for a season (cached 3h). Returns [] if not published."""
    with _NFL_LOCK:
        hit = _NFL_CACHE.get(year)
        if hit and time.time() - hit[0] < 10800:
            return hit[1]
    try:
        r = requests.get(_NFLV.format(y=year), timeout=40)
        if r.status_code != 200:
            rows = []
        else:
            rows = []
            for x in csv.DictReader(io.StringIO(r.text)):
                if x.get("season_type") != "REG": continue
                rows.append({k: x.get(k, "") for k in _NFL_KEEP})
    except Exception:
        rows = []
    with _NFL_LOCK:
        _NFL_CACHE[year] = (time.time(), rows)
    return rows

def _nfl_years():
    """(current, prior) seasons that actually have data."""
    cur = _get_nfl_season()
    if not _nfl_rows(cur):
        cur -= 1
    return cur, cur - 1

def _f(v):
    try: return float(v)
    except Exception: return 0.0

def _nfl_player_season(rows, pid):
    mine = [r for r in rows if r["player_id"] == pid]
    gp = len({r["week"] for r in mine if (_f(r["carries"]) + _f(r["targets"])) > 0})
    if not mine or gp == 0: return None
    s = lambda k: sum(_f(r[k]) for r in mine)
    return {"gp": gp, "rush_td": s("rushing_tds"), "rec_td": s("receiving_tds"),
            "tgt": s("targets"), "rec": s("receptions"), "rec_yds": s("receiving_yards"),
            "att": s("carries"), "rush_yds": s("rushing_yards"), "pos": mine[-1]["position"]}

@app.route("/nfl/search")
def nfl_search():
    name = request.args.get("name","").strip().lower()
    if not name:
        return jsonify({"error": "name required"}), 400
    try:
        cur, prior = _nfl_years()
        toks = name.split()
        best = {}
        for yr in (cur, prior):
            for r in _nfl_rows(yr):
                if r["position"] not in ("RB","WR","TE","FB"): continue
                n = r["player_display_name"].lower()
                if all(t in n for t in toks):
                    e = best.setdefault(r["player_id"], {"id": r["player_id"], "name": r["player_display_name"],
                                                         "position": r["position"], "team": r["team"], "n": 0, "yr": yr})
                    if yr == cur or e["yr"] != cur:
                        e["team"] = r["team"]; e["yr"] = max(e["yr"], yr)
                    e["n"] += _f(r["carries"]) + _f(r["targets"])
        res = sorted(best.values(), key=lambda e: -e["n"])[:3]
        if not res:
            return jsonify({"error": f"No RB/WR/TE found for '{name}'"}), 404
        return jsonify({"results": [{k: e[k] for k in ("id","name","position","team")} for e in res]})
    except Exception as e:
        return jsonify({"error": str(e)}), 404

@app.route("/nfl/player/<player_id>")
def nfl_player(player_id):
    ck = f"nfl_player_nv:{player_id}"
    cached = cget(ck)
    if cached: return jsonify(cached)
    try:
        cur, prior = _nfl_years()
        s1 = _nfl_player_season(_nfl_rows(cur), player_id)
        s2 = _nfl_player_season(_nfl_rows(prior), player_id)
        if not s1 and not s2:
            raise ValueError("No NFL stats found for that player")
        def rate(s, k): return s[k] / s["gp"] if s else 0.0
        def blend(k):
            if s1 and s2: return rate(s1,k)*0.6 + rate(s2,k)*0.4
            return rate(s1 or s2, k)
        main = s1 or s2
        pos = main["pos"]
        tdpg = blend("rush_td") + blend("rec_td")
        att_pg, tgt_pg = blend("att"), blend("tgt")
        # Red-zone looks aren't in the public feed; estimate from carries/targets
        rz_pg = att_pg*0.09 + tgt_pg*0.08 if pos in ("RB","FB") else tgt_pg*0.09
        d = {"GP": main["gp"], "pos": pos,
             "TD": int(main["rush_td"]+main["rec_td"]), "rec_TD": int(main["rec_td"]), "rush_TD": int(main["rush_td"]),
             "TDPG": round(tdpg,3), "TGT": int(main["tgt"]), "TGT_PG": round(tgt_pg,2),
             "REC": int(main["rec"]), "REC_YDS": main["rec_yds"], "REC_YPG": round(blend("rec_yds"),1),
             "RUSH_ATT": int(main["att"]), "RUSH_YDS": main["rush_yds"], "RUSH_YPG": round(blend("rush_yds"),1),
             "ATT_PG": round(att_pg,2), "RZ_LOOKS": 0, "RZ_PG": round(rz_pg,2),
             "seasons": f"{prior}+{cur}" if (s1 and s2) else str(cur if s1 else prior),
             "small_sample": main["gp"] < 3, "season_used": cur if s1 else prior}
        cset(ck, d)
        return jsonify(d)
    except Exception as e:
        return jsonify({"error": str(e)}), 404

@app.route("/nfl/defense/<team>")
def nfl_defense(team):
    team = team.upper()
    ck = f"nfl_def_nv:{team}"
    cached = cget(ck)
    if cached: return jsonify(cached)
    try:
        cur, prior = _nfl_years()
        def agg(yr):
            rows = _nfl_rows(yr)
            per = {}   # team -> {weeks:set, td, yds, pts}
            for r in rows:
                t = r["opponent_team"]          # stats earned AGAINST t
                if not t: continue
                a = per.setdefault(t, {"wk": set(), "td": 0.0, "yds": 0.0, "pts": 0.0})
                a["wk"].add(r["week"])
                td = _f(r["rushing_tds"]) + _f(r["receiving_tds"])
                a["td"] += td
                a["yds"] += _f(r["passing_yards"]) + _f(r["rushing_yards"])
                a["pts"] += td*6 + _f(r["pat_made"]) + _f(r["fg_made"])*3
            return per
        a1, a2 = agg(cur), agg(prior)
        def pg(per, t, k):
            a = per.get(t)
            return a[k]/len(a["wk"]) if a and a["wk"] else None
        def lg(per, k):
            v = [x[k]/len(x["wk"]) for x in per.values() if x["wk"]]
            return sum(v)/len(v) if v else None
        out = {}
        for k in ("td","yds","pts"):
            c, p = pg(a1, team, k), pg(a2, team, k)
            if c is None and p is None: raise ValueError(f"No defensive data for {team}")
            val = c if p is None else (p if c is None else c*0.6 + p*0.4)
            if k == "td":   # rescale so the league average equals the model's 2.20 baseline
                lc, lp = lg(a1,k), lg(a2,k)
                lgv = lc if lp is None else (lp if lc is None else lc*0.6 + lp*0.4)
                val = val / lgv * 2.20
            out[k] = val
        d = {"GP": len(a1.get(team,{}).get("wk",[])) or 17, "TD_allowed": 0,
             "TDPG": round(out["td"],2), "PTS_pg": round(out["pts"],1), "YDS_pg": round(out["yds"],0),
             "live": True, "season": cur}
        cset(ck, d)
        return jsonify(d)
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nfl/teams")
def nfl_teams_list():
    return jsonify(NFL_TEAMS_MAP)



if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n⚾  HR Backend running on port {port}\n")
    app.run(host="0.0.0.0", port=port, debug=False)
