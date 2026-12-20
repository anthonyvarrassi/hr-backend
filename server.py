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

_SAV = {}
def _savant_rows(kind, season, minq):
    k = (kind, season)
    hit = _SAV.get(k)
    if hit and time.time() - hit[0] < 6*3600:
        return hit[1]
    import csv
    from io import StringIO
    url = (f"https://baseballsavant.mlb.com/leaderboard/expected_statistics"
           f"?type={kind}&year={season}&position=&team=&min={minq}&csv=true")
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    rows = {str(x.get("player_id","")).strip(): x for x in csv.DictReader(StringIO(r.text))}
    _SAV[k] = (time.time(), rows)
    return rows

def savant_batter(pid, season):
    try:
        row = _savant_rows("batter", season, 10).get(str(pid))
        if row:
            b = float(row.get("barrel_batted_rate", 0))
            h = float(row.get("hard_hit_percent", 0))
            if b > 0:
                return round(b/100,4), round(h/100,4)
    except Exception:
        pass
    return None, None

def savant_pitcher(pid, season):
    try:
        row = _savant_rows("pitcher", season, 5).get(str(pid))
        if row:
            b = float(row.get("barrel_batted_rate", 0))
            if b > 0:
                return round(b/100,4)
    except Exception:
        pass
    return None



# ── Public track record (pushed from the owner's Tracker, shown on the homepage) ──
_REC_FILE = os.path.join(os.environ.get("TMPDIR", "/tmp"), "be_record.json")
_REC = {}

def _rec_load():
    global _REC
    if _REC:
        return _REC
    try:
        with open(_REC_FILE) as f:
            _REC = json.load(f)
    except Exception:
        _REC = {}
    return _REC

def _rec_num(v, lo=-1e6, hi=1e6):
    v = float(v)
    if v != v or v < lo or v > hi:
        raise ValueError("bad number")
    return v

@app.route("/record", methods=["GET", "POST"])
def record():
    global _REC
    if request.method == "GET":
        r = _rec_load()
        return jsonify(r if r else {"set": False})
    key = os.environ.get("RECORD_KEY", "")
    if not key or request.headers.get("X-Record-Key", "") != key:
        return jsonify({"error": "forbidden"}), 403
    try:
        b = request.get_json(force=True) or {}
        out = {"set": True, "updated": int(time.time()), "all": {}, "by": {}}
        def one(d):
            return {"w": int(_rec_num(d.get("w", 0), 0, 1e6)), "l": int(_rec_num(d.get("l", 0), 0, 1e6)),
                    "net": round(_rec_num(d.get("net", 0)), 2), "staked": round(_rec_num(d.get("staked", 0), 0), 2)}
        out["all"] = one(b.get("all", {}))
        for sp in ("mlb", "nhl", "nfl"):
            if isinstance(b.get("by", {}).get(sp), dict):
                out["by"][sp] = one(b["by"][sp])
    except Exception:
        return jsonify({"error": "bad payload"}), 400
    _REC = out
    try:
        with open(_REC_FILE, "w") as f:
            json.dump(out, f)
    except Exception:
        pass
    return jsonify({"ok": True})

@app.route("/health")
def health():
    key_set = bool(os.environ.get("ANTHROPIC_API_KEY",""))
    return jsonify({"status":"ok","season":SEASON,"anthropic_key_set": key_set,
                    "odds_key_set": bool(os.environ.get("ODDS_API_KEY","")),
                    "record_key_set": bool(os.environ.get("RECORD_KEY",""))})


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




# ═══════════════════════════════════════════════════════════════
# NHL ROUTES
# ═══════════════════════════════════════════════════════════════

NHL      = "https://api-web.nhle.com/v1"
NHL_STATS= "https://api.nhle.com/stats/rest/en"

from datetime import date as _date

def _get_nhl_season_ids():
    """Returns (current, prior, prior2) NHL season ids. New season starts in October."""
    today = _date.today()
    y = today.year if today.month >= 10 else today.year - 1
    mk = lambda start: start * 10000 + (start + 1)
    return mk(y), mk(y - 1), mk(y - 2)

def _nhl_label(sid):
    sid = int(sid)
    return f"{sid // 10000}-{str(sid % 10000)[2:]}"

def _get_nfl_season():
    today = _date.today()
    return today.year if today.month >= 9 else today.year - 1

NHL_SEASON_2526, NHL_SEASON_2425, NHL_SEASON_2324 = _get_nhl_season_ids()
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
            resp = getattr(e, "response", None)
            if i == 2 or (resp is not None and 400 <= resp.status_code < 500): raise
            time.sleep(0.5)


def get_nhl_season():
    """Return current/most recent NHL season code."""
    try:
        data = nhl_get(f"{NHL}/standings/now")
        return NHL_SEASON_2627
    except Exception:
        return NHL_SEASON_2526


def _search_tables(name):
    """Find players by name in the roster tables the slate already loaded (works even when the NHL stats site is down)."""
    try:
        sidx, gidx, _a, _b = _nhl_tables()
    except Exception:
        return []
    q = _norm(name); parts = q.split()
    if not parts: return []
    def hit(n):
        np_ = n.split()
        if n == q: return 0
        if len(parts) == 1: return 1 if np_ and np_[-1] == parts[0] else (2 if parts[0] in n else None)
        if np_ and np_[-1] == parts[-1] and np_[0][:1] == parts[0][:1]: return 1
        return 2 if q in n else None
    found = []
    for tm, gl in gidx.items():
        for g in gl:
            h = hit(_norm(g["name"]))
            if h is not None: found.append((h, -g.get("gs", 0), {"id": g["id"], "name": g["name"], "position": "G", "team": tm}))
    for k, v in sidx.items():
        h = hit(k)
        if h is not None:
            for e in v: found.append((h, 0, {"id": e["id"], "name": e["name"], "position": "", "team": e["team"]}))
    found.sort(key=lambda x: (x[0], x[1]))
    return [f[2] for f in found[:8]]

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

        for season_id in [NHL_SEASON_2526, NHL_SEASON_2425, NHL_SEASON_2324]:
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


NHL_W = [0.50, 0.30, 0.20]   # newest season first

def _nhl_blend(seasons, keys):
    """seasons: list of dicts (newest first, None if missing). Weighted per-game blend."""
    have = [(w, x) for w, x in zip(NHL_W, seasons) if x]
    tot = sum(w for w, _ in have)
    main = have[0][1]
    out = {}
    for k in keys:
        out[k] = sum(w/tot * (x[k]/x["gp"]) for w, x in have) * main["gp"]
    return out

_REST_DOWN = {"until": 0}

def nhl_rest(url, params):
    """NHL stats-REST call with one short attempt; if it fails, pause it for 5 min so the app uses the other NHL site."""
    if time.time() < _REST_DOWN["until"]:
        raise RuntimeError("stats API paused")
    try:
        r = requests.get(url, params=params, headers=UA, timeout=6)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        _REST_DOWN["until"] = time.time() + 300
        _NHL_ERR["msg"] = f"stats API: {str(e)[:110]}"
        raise

def _toi_sec(t):
    try:
        parts = [int(x) for x in str(t or "0:00").split(":")]
        return parts[0]*3600 + parts[1]*60 + parts[2] if len(parts) == 3 else parts[0]*60 + parts[1]
    except Exception:
        return 0

def _gamelog(pid, sid):
    try:
        return nhl_get(f"{NHL}/player/{pid}/game-log/{sid}/2").get("gameLog", []) or []
    except Exception:
        return []

def _skater_season_gl(pid, sid):
    gl = _gamelog(pid, sid)
    if not gl: return None
    n = len(gl); a = lambda k: sum(int(x.get(k, 0) or 0) for x in gl)
    avg = sum(_toi_sec(x.get("toi")) for x in gl) // n
    return {"gp": n, "goals": a("goals"), "assists": a("assists"), "shots": a("shots"),
            "ppg": a("powerPlayGoals"), "ppp": a("powerPlayPoints"),
            "toi": f"{avg // 60}:{avg % 60:02d}", "plus_m": a("plusMinus")}

def _goalie_season_gl(pid, sid):
    gl = [x for x in _gamelog(pid, sid) if _toi_sec(x.get("toi")) > 0]
    if not gl: return None
    a = lambda k: sum(int(x.get(k, 0) or 0) for x in gl)
    sa, ga = a("shotsAgainst"), a("goalsAgainst")
    mins = sum(_toi_sec(x.get("toi")) for x in gl) / 60.0
    return {"gp": len(gl), "wins": sum(1 for x in gl if str(x.get("decision", "")).upper() == "W"),
            "gaa": round(ga * 60.0 / mins, 3) if mins else 0.0,
            "sv": round((sa - ga) / sa, 4) if sa else 0.0,
            "sa": sa, "ga": ga,
            "so": sum(1 for x in gl if int(x.get("goalsAgainst", 0) or 0) == 0 and _toi_sec(x.get("toi")) >= 3540)}

def get_skater_stats(pid, season=None):
    """Skater stats from the NHL Stats API: current season + two prior seasons, weighted 50/30/20."""
    ck = f"nhl_skater_blend3:{pid}:{NHL_SEASON_2526}"
    cached = cget(ck)
    if cached: return cached
    ids = [NHL_SEASON_2526, NHL_SEASON_2425, NHL_SEASON_2324]

    def fetch_season(sid):
        try:
            data = nhl_rest("https://api.nhle.com/stats/rest/en/skater/summary", {
                "limit": 1, "start": 0,
                "cayenneExp": f"playerId={pid} and seasonId={sid} and gameTypeId=2"})
            rows = data.get("data", [])
            if rows:
                s = rows[0]
                gp = int(s.get("gamesPlayed", 0))
                if gp > 0:
                    return {"gp": gp, "goals": int(s.get("goals", 0)), "assists": int(s.get("assists", 0)),
                            "shots": int(s.get("shots", 0)), "ppg": int(s.get("ppGoals", 0)),
                            "ppp": int(s.get("ppPoints", 0)), "toi": s.get("timeOnIcePerGame", "0:00"),
                            "plus_m": int(s.get("plusMinus", 0))}
        except Exception:
            pass
        return _skater_season_gl(pid, sid)       # backup: the NHL game log

    ss = [fetch_season(i) for i in ids]
    if not any(ss):
        raise ValueError(f"No NHL skater stats found for player {pid}")
    main = next(x for x in ss if x)
    b = _nhl_blend(ss, ["goals","assists","shots","ppg","ppp","plus_m"])
    gp = main["gp"]
    goals, assists, shots = round(b["goals"]), round(b["assists"]), round(b["shots"])
    ppg, ppp = round(b["ppg"]), round(b["ppp"])
    used = [_nhl_label(i) for i, x in zip(ids, ss) if x][::-1]
    result = {
        "GP": gp, "G": goals, "A": assists, "PTS": goals+assists, "S": shots,
        "S_pct": round(goals/shots*100,1) if shots>0 else 0,
        "PPG": ppg, "PPP": ppp,
        "GPG": round(b["goals"]/gp,4) if gp>0 else 0,
        "SPG": round(b["shots"]/gp,2) if gp>0 else 0,
        "PPGPG": round(b["ppg"]/gp,3) if gp>0 else 0,
        "TOI": main["toi"], "plusMinus": round(b["plus_m"]),
        "small_sample": gp < 10,
        "seasons": " + ".join(used),
        "season_used": NHL_SEASON_2526,
    }
    cset(ck, result)
    return result


def get_goalie_stats(pid, season=None):
    """Goalie stats from the NHL Stats API: current season + two prior seasons, weighted 50/30/20."""
    ck = f"nhl_goalie_blend3:{pid}:{NHL_SEASON_2526}"
    cached = cget(ck)
    if cached: return cached
    ids = [NHL_SEASON_2526, NHL_SEASON_2425, NHL_SEASON_2324]

    def fetch_goalie_season(sid):
        try:
            data = nhl_rest("https://api.nhle.com/stats/rest/en/goalie/summary", {
                "limit": 1, "start": 0,
                "cayenneExp": f"playerId={pid} and seasonId={sid} and gameTypeId=2"})
            rows = data.get("data", [])
            if rows:
                s = rows[0]
                gp = int(s.get("gamesPlayed", 0))
                if gp > 0:
                    return {"gp": gp, "wins": int(s.get("wins", 0)),
                            "gaa": float(s.get("goalsAgainstAverage", 0) or 0),
                            "sv": float(s.get("savePct", 0) or 0),
                            "sa": int(s.get("shotsAgainst", 0)), "ga": int(s.get("goalsAgainst", 0)),
                            "so": int(s.get("shutouts", 0))}
        except Exception:
            pass
        return _goalie_season_gl(pid, sid)       # backup: the NHL game log

    ss = [fetch_goalie_season(i) for i in ids]
    if not any(ss):
        raise ValueError(f"No NHL goalie stats found for player {pid}")
    main = next(x for x in ss if x)
    have = [(w, x) for w, x in zip(NHL_W, ss) if x]
    tot = sum(w for w, _ in have)
    gaa = round(sum(w/tot*x["gaa"] for w, x in have), 2)
    sv  = round(sum(w/tot*x["sv"]  for w, x in have), 3)
    b = _nhl_blend(ss, ["sa","ga"])
    gp = main["gp"]
    sa, ga = round(b["sa"]), round(b["ga"])
    used = [_nhl_label(i) for i, x in zip(ids, ss) if x][::-1]
    result = {
        "GP": gp, "W": main["wins"], "GAA": gaa, "SV_PCT": sv,
        "SA": sa, "GA": ga, "SO": main["so"],
        "SAPG": round(sa/gp,1) if gp>0 else 0,
        "small_sample": gp < 5,
        "seasons": " + ".join(used),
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
            f'Return the actual {_nhl_label(NHL_SEASON_2526)} NHL season goals against stats for the {team_name} ({team_abbr}). '
            f'These must be real stats unique to this team, not league averages. '
            f'Context: elite defenses (FLA, CAR, DAL) allow ~2.5-2.7 goals/game, '
            f'average teams allow ~2.8-3.1 goals/game, poor defenses (SJS, ANA, CHI) allow ~3.3-3.8 goals/game. '
            f'JSON keys: GP(int 82), GA(int total goals against), '
            f'GAPG(float goals against per game for {team_name} specifically), '
            f'GF(int total goals for), live(bool false). '
            f'Return only real {_nhl_label(NHL_SEASON_2526)} stats for {team_name}.'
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
        results = _search_tables(name) or search_nhl_player(name)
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
    """(current, prior, prior2) seasons; current falls back a year if not yet published."""
    cur = _get_nfl_season()
    if not _nfl_rows(cur):
        cur -= 1
    return cur, cur - 1, cur - 2

NFL_W = [0.50, 0.30, 0.20]   # newest season first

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
        cur, prior, prior2 = _nfl_years()
        toks = name.split()
        best = {}
        for yr in (cur, prior, prior2):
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
    ck = f"nfl_player_nv3:{player_id}"
    cached = cget(ck)
    if cached: return jsonify(cached)
    try:
        yrs = _nfl_years()
        ss = [_nfl_player_season(_nfl_rows(y), player_id) for y in yrs]
        if not any(ss):
            raise ValueError("No NFL stats found for that player")
        have = [(w, x) for w, x in zip(NFL_W, ss) if x]
        tot = sum(w for w, _ in have)
        main = have[0][1]
        def blend(k): return sum(w/tot * x[k]/x["gp"] for w, x in have)
        pos = main["pos"]
        tdpg = blend("rush_td") + blend("rec_td")
        att_pg, tgt_pg = blend("att"), blend("tgt")
        # Red-zone looks aren't in the public feed; estimate from carries/targets
        rz_pg = att_pg*0.09 + tgt_pg*0.08 if pos in ("RB","FB") else tgt_pg*0.09
        used = [str(y) for y, x in zip(yrs, ss) if x][::-1]
        newest = next(y for y, x in zip(yrs, ss) if x)
        d = {"GP": main["gp"], "pos": pos,
             "TD": int(main["rush_td"]+main["rec_td"]), "rec_TD": int(main["rec_td"]), "rush_TD": int(main["rush_td"]),
             "TDPG": round(tdpg,3), "TGT": int(main["tgt"]), "TGT_PG": round(tgt_pg,2),
             "REC": int(main["rec"]), "REC_YDS": main["rec_yds"], "REC_YPG": round(blend("rec_yds"),1),
             "RUSH_ATT": int(main["att"]), "RUSH_YDS": main["rush_yds"], "RUSH_YPG": round(blend("rush_yds"),1),
             "ATT_PG": round(att_pg,2), "RZ_LOOKS": 0, "RZ_PG": round(rz_pg,2),
             "seasons": " + ".join(used),
             "small_sample": main["gp"] < 3, "season_used": newest}
        cset(ck, d)
        return jsonify(d)
    except Exception as e:
        return jsonify({"error": str(e)}), 404

@app.route("/nfl/defense/<team>")
def nfl_defense(team):
    team = team.upper()
    ck = f"nfl_def_nv3:{team}"
    cached = cget(ck)
    if cached: return jsonify(cached)
    try:
        yrs = _nfl_years()
        def agg(yr):
            per = {}   # team -> weeks, td, yds, pts earned AGAINST that team
            for r in _nfl_rows(yr):
                t = r["opponent_team"]
                if not t: continue
                a = per.setdefault(t, {"wk": set(), "td": 0.0, "yds": 0.0, "pts": 0.0})
                a["wk"].add(r["week"])
                td = _f(r["rushing_tds"]) + _f(r["receiving_tds"])
                a["td"] += td
                a["yds"] += _f(r["passing_yards"]) + _f(r["rushing_yards"])
                a["pts"] += td*6 + _f(r["pat_made"]) + _f(r["fg_made"])*3
            return per
        aggs = [agg(y) for y in yrs]
        def pg(per, t, k):
            a = per.get(t)
            return a[k]/len(a["wk"]) if a and a["wk"] else None
        def lg(per, k):
            v = [x[k]/len(x["wk"]) for x in per.values() if x["wk"]]
            return sum(v)/len(v) if v else None
        def wavg(vals):
            have = [(w, v) for w, v in zip(NFL_W, vals) if v is not None]
            if not have: return None
            tot = sum(w for w, _ in have)
            return sum(w/tot*v for w, v in have)
        out = {}
        for k in ("td","yds","pts"):
            val = wavg([pg(a, team, k) for a in aggs])
            if val is None: raise ValueError(f"No defensive data for {team}")
            if k == "td":   # league average scaled to the model's 2.20 baseline
                val = val / wavg([lg(a, k) for a in aggs]) * 2.20
            out[k] = val
        newest = next(y for y, a in zip(yrs, aggs) if team in a)
        gp = len(aggs[yrs.index(newest)].get(team, {}).get("wk", [])) or 17
        d = {"GP": gp, "TD_allowed": 0, "TDPG": round(out["td"],2),
             "PTS_pg": round(out["pts"],1), "YDS_pg": round(out["yds"],0),
             "live": True, "season": newest}
        cset(ck, d)
        return jsonify(d)
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/nfl/teams")
def nfl_teams_list():
    return jsonify(NFL_TEAMS_MAP)



# ═══════════════════════════════════════════════════════════════
# AUTOMATIC SLATE — FanDuel odds via The Odds API (key in ODDS_API_KEY)
# ═══════════════════════════════════════════════════════════════
import unicodedata, re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

CT = ZoneInfo("America/Chicago")
ODDS_BASE = "https://api.the-odds-api.com/v4"
SLATE_CFG = {
    "mlb": {"key": "baseball_mlb",         "market": "batter_home_runs"},
    "nhl": {"key": "icehockey_nhl",        "market": "player_goal_scorer_anytime"},
    "nfl": {"key": "americanfootball_nfl", "market": "player_anytime_td"},
}
_ODDS_META = {"remaining": None}
_SLATE_CACHE = {}
_BIG_CACHE = {}   # long-lived lookups (rosters, nhl player tables): key -> (ts, value)

def _big(key, ttl, fn):
    hit = _BIG_CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    v = fn()
    _BIG_CACHE[key] = (time.time(), v)
    return v

def _norm(n):
    n = unicodedata.normalize("NFKD", n or "")
    n = "".join(c for c in n if not unicodedata.combining(c)).lower()
    n = re.sub(r"[.'’`\-]", " ", n)
    n = re.sub(r"[^a-z0-9 ]", "", n)
    parts = [p for p in n.split() if p not in ("jr", "sr", "ii", "iii", "iv")]
    return " ".join(parts)

def _find_name(index, name):
    """index: normalized name -> list of entries. Exact match, else same last name + first initial."""
    n = _norm(name)
    if n in index: return index[n]
    parts = n.split()
    if len(parts) < 2: return []
    out = []
    for k, v in index.items():
        kp = k.split()
        if len(kp) >= 2 and kp[-1] == parts[-1] and kp[0][:1] == parts[0][:1]:
            out.extend(v)
    return out

def _odds_get(path, params):
    key = os.environ.get("ODDS_API_KEY", "")
    if not key:
        raise ValueError("ODDS_API_KEY is not set. Add it in Railway → Variables.")
    p = dict(params); p["apiKey"] = key
    r = requests.get(ODDS_BASE + path, params=p, timeout=25)
    if r.status_code != 200:
        raise ValueError(f"Odds API error {r.status_code}: {r.text[:160]}")
    rem = r.headers.get("x-requests-remaining")
    if rem is not None: _ODDS_META["remaining"] = rem
    return r.json()

def _window(day):
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=5)
    if day == "7d": return start, now + timedelta(days=7)
    if day == "3d": return start, now + timedelta(days=3)
    end_ct = datetime.now(CT).replace(hour=23, minute=59, second=59, microsecond=0)
    return start, end_ct.astimezone(timezone.utc) + timedelta(hours=3)

def _fetch_props(sport, day):
    cfg = SLATE_CFG[sport]
    start, end = _window(day)
    events = _odds_get(f"/sports/{cfg['key']}/events", {"dateFormat": "iso"})
    keep = []
    for ev in events:
        t = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if start <= t <= end: keep.append((ev, t))

    def one(item):
        ev, t = item
        try:
            d = _odds_get(f"/sports/{cfg['key']}/events/{ev['id']}/odds", {
                "regions": "us", "markets": cfg["market"],
                "bookmakers": "fanduel", "oddsFormat": "american"})
        except Exception as e:
            return ev, t, [], str(e)
        best = {}
        for bk in d.get("bookmakers", []):
            if bk.get("key") != "fanduel": continue
            for m in bk.get("markets", []):
                if m.get("key") != cfg["market"]: continue
                for o in m.get("outcomes", []):
                    nm = (o.get("name") or "").lower()
                    if nm not in ("over", "yes"): continue
                    pt = o.get("point")
                    if pt is not None and float(pt) != 0.5: continue
                    player = o.get("description") or ""
                    if player and o.get("price") is not None:
                        best[player] = int(o["price"])
        return ev, t, [{"player": p, "odds": od} for p, od in best.items()], None

    with ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(one, keep))

# ── MLB ──
def _mlb_rosters(team_id):
    def go():
        d = mlb(f"/teams/{team_id}/roster", {"rosterType": "active"})
        idx = {}
        for x in d.get("roster", []):
            p = x.get("person", {})
            idx.setdefault(_norm(p.get("fullName", "")), []).append(
                {"id": p.get("id"), "name": p.get("fullName"), "type": x.get("position", {}).get("type", "")})
        return idx
    return _big(f"roster:{team_id}", 6*3600, go)

def _mlb_games(date_str):
    def go():
        d = mlb("/schedule", {"sportId": 1, "date": date_str, "hydrate": "probablePitcher,team"})
        out = []
        for dt in d.get("dates", []):
            out.extend(dt.get("games", []))
        return out
    return _big(f"sched:{date_str}", 900, go)

def _team_match(name, cand):
    a, b = _norm(name), _norm(cand)
    return a == b or a.split()[-1] == b.split()[-1]

def resolve_mlb(fetched):
    games, props, skipped = [], [], []
    abbr_by_id = TEAM_IDS
    for ev, t, plist, err in fetched:
        d = t.astimezone(CT).strftime("%Y-%m-%d")
        cands = _mlb_games(d) + _mlb_games((t.astimezone(CT) - timedelta(days=1)).strftime("%Y-%m-%d"))
        g = None; bestdiff = None
        for x in cands:
            h, a = x["teams"]["home"]["team"], x["teams"]["away"]["team"]
            if _team_match(ev["home_team"], h["name"]) and _team_match(ev["away_team"], a["name"]):
                gd = datetime.fromisoformat(x["gameDate"].replace("Z", "+00:00"))
                diff = abs((gd - t).total_seconds())
                if bestdiff is None or diff < bestdiff: g, bestdiff = x, diff
        if not g:
            skipped.append({"player": f'{ev["away_team"]} @ {ev["home_team"]}', "reason": "game not found in MLB schedule"}); continue
        hm, aw = g["teams"]["home"], g["teams"]["away"]
        hab, aab = abbr_by_id.get(hm["team"]["id"], "?"), abbr_by_id.get(aw["team"]["id"], "?")
        gi = len(games)
        def pit(side):
            pp = side.get("probablePitcher")
            return {"id": pp["id"], "name": pp["fullName"]} if pp else None
        games.append({"id": ev["id"], "label": f"{aab} @ {hab}", "time": ev["commence_time"],
                      "home": hab, "away": aab,
                      "starter": {"home": pit(hm), "away": pit(aw)}})
        rost = {"home": _mlb_rosters(hm["team"]["id"]), "away": _mlb_rosters(aw["team"]["id"])}
        for pr in plist:
            found = None
            for side in ("home", "away"):
                m = [e for e in _find_name(rost[side], pr["player"]) if e["type"] != "Pitcher"]
                if m: found = (side, m[0]); break
            if not found:
                skipped.append({"player": pr["player"], "reason": "not on an active roster"}); continue
            side, ent = found
            opp_side = "away" if side == "home" else "home"
            props.append({"player": ent["name"], "pid": ent["id"], "odds": pr["odds"], "gid": gi,
                          "team": hab if side == "home" else aab,
                          "opp": aab if side == "home" else hab, "opp_side": opp_side,
                          "park": PARK.get(hab, 1.0)})
    return games, props, skipped

# ── NHL ──
NHL_ABBR_BY_NAME = {_norm(n): a for a, n in NHL_TEAMS.items()}
NHL_ABBR_BY_NAME["utah hockey club"] = "UTA"; NHL_ABBR_BY_NAME["utah mammoth"] = "UTA"
NHL_ABBR_BY_NAME["utah"] = "UTA"

def _nhl_abbr(name):
    n = _norm(name)
    if n in NHL_ABBR_BY_NAME: return NHL_ABBR_BY_NAME[n]
    last = n.split()[-1]
    for k, a in NHL_ABBR_BY_NAME.items():
        if k.split()[-1] == last: return a
    return None

def _nhl_pull(kind, sid):
    """All players for a season from the NHL Stats API. Tries one big request, then pages."""
    exp = f"seasonId={sid} and gameTypeId=2"
    url = f"https://api.nhle.com/stats/rest/en/{kind}/summary"
    try:
        rows = nhl_get(url, {"limit": -1, "start": 0, "cayenneExp": exp}).get("data", [])
    except Exception as e:
        rows = []; _NHL_ERR["msg"] = f"stats API: {str(e)[:110]}"
    if len(rows) >= (400 if kind == "skater" else 50):
        return rows
    rows, start = [], 0
    for _ in range(20):
        try:
            chunk = nhl_get(url, {"limit": 100, "start": start, "cayenneExp": exp}).get("data", [])
        except Exception as e:
            _NHL_ERR["msg"] = f"stats API: {str(e)[:110]}"
            break
        if not chunk: break
        rows.extend(chunk); start += 100
        if len(chunk) < 100: break
    return rows

_NHL_ERR = {"msg": ""}
_NHL_LAST_GOOD = {"val": None, "t": 0, "src": ""}

def _nm(o, k):
    v = o.get(k)
    return (v.get("default", "") if isinstance(v, dict) else (v or "")).strip()

def _nhl_tables_from_clubs():
    """Backup source: each team's current roster stats from api-web.nhle.com (a different host than the stats API)."""
    from concurrent.futures import ThreadPoolExecutor
    def one(tm):
        try: return tm, nhl_get(f"{NHL}/club-stats/{tm}/now")
        except Exception as e:
            _NHL_ERR["msg"] = f"club-stats {tm}: {str(e)[:90]}"; return tm, None
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, ["UTA" if t == "ARI" else t for t in NHL_TEAMS.keys()]))   # Utah is UTA on the NHL site
    sidx, gidx, nsk, ngl = {}, {}, 0, 0
    for tm, d in res:
        if not d: continue
        for x in d.get("skaters", []):
            name = (_nm(x, "firstName") + " " + _nm(x, "lastName")).strip()
            if not name or not x.get("playerId"): continue
            sidx.setdefault(_norm(name), []).append({"id": x["playerId"], "name": name, "team": tm}); nsk += 1
        for x in d.get("goalies", []):
            name = (_nm(x, "firstName") + " " + _nm(x, "lastName")).strip()
            if not name or not x.get("playerId"): continue
            gp = int(x.get("gamesPlayed") or 0)
            gidx.setdefault(tm, []).append({"id": x["playerId"], "name": name, "gs": int(x.get("gamesStarted") or gp), "gp": gp}); ngl += 1
    for tm in gidx: gidx[tm].sort(key=lambda g: (-g["gs"], -g["gp"]))
    return sidx, gidx, nsk, ngl

def _nhl_tables():
    hit = _BIG_CACHE.get("nhltables")
    if hit and time.time() - hit[0] < 3*3600 and hit[1][0]:
        return hit[1]
    sid = NHL_SEASON_2526
    _NHL_ERR["msg"] = ""
    sk, gl = _nhl_pull("skater", sid), _nhl_pull("goalie", sid)
    src = "stats API"
    sidx, gidx = {}, {}
    for r in sk:
        tm = (r.get("teamAbbrevs") or "").split(",")[-1].strip()
        sidx.setdefault(_norm(r.get("skaterFullName", "")), []).append(
            {"id": r.get("playerId"), "name": r.get("skaterFullName"), "team": tm})
    for r in gl:
        tm = (r.get("teamAbbrevs") or "").split(",")[-1].strip()
        gidx.setdefault(tm, []).append(
            {"id": r.get("playerId"), "name": r.get("goalieFullName"),
             "gs": int(r.get("gamesStarted") or 0), "gp": int(r.get("gamesPlayed") or 0)})
    for tm in gidx: gidx[tm].sort(key=lambda x: (-x["gs"], -x["gp"]))
    val = (sidx, gidx, len(sk), len(gl))
    if not sk:                                   # main source came back empty -> try the backup source
        try:
            v2 = _nhl_tables_from_clubs()
            if v2[2]: val, src = v2, "team rosters"
        except Exception as e:
            _NHL_ERR["msg"] = f"club-stats: {str(e)[:100]}"
    if val[2]:                                   # good table: remember it
        _BIG_CACHE["nhltables"] = (time.time(), val)
        _NHL_LAST_GOOD.update(val=val, t=time.time(), src=src)
    elif _NHL_LAST_GOOD["val"]:                  # nothing now: reuse the last good table rather than skipping everyone
        return _NHL_LAST_GOOD["val"]
    return val

@app.route("/slate/debug/nhl")
def slate_debug_nhl():
    try:
        sidx, gidx, nsk, ngl = _nhl_tables()
        sample = [v[0] for v in list(sidx.values())[:3]]
        return jsonify({"season_id": NHL_SEASON_2526, "skaters_loaded": nsk, "goalies_loaded": ngl,
                        "source": _NHL_LAST_GOOD["src"], "last_error": _NHL_ERR["msg"],
                        "teams_with_goalies": sorted(gidx.keys()), "sample_skaters": sample})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

def resolve_nhl(fetched):
    sidx, gidx, _nsk, _ngl = _nhl_tables()
    games, props, skipped = [], [], []
    for ev, t, plist, err in fetched:
        h, a = _nhl_abbr(ev["home_team"]), _nhl_abbr(ev["away_team"])
        if not h or not a:
            skipped.append({"player": f'{ev["away_team"]} @ {ev["home_team"]}', "reason": "team not recognized"}); continue
        def goalie(tm):
            g = (gidx.get(tm) or [None])[0]
            return {"id": g["id"], "name": g["name"]} if g else None
        gi = len(games)
        games.append({"id": ev["id"], "label": f"{a} @ {h}", "time": ev["commence_time"], "home": h, "away": a,
                      "starter": {"home": goalie(h), "away": goalie(a)}})
        for pr in plist:
            m = [e for e in _find_name(sidx, pr["player"]) if e["team"] in (h, a)]
            if not m:
                skipped.append({"player": pr["player"], "reason": f"no {_nhl_label(NHL_SEASON_2526)} skater stats found ({_nsk} skaters loaded)" + (f" · {_NHL_ERR['msg']}" if (not _nsk and _NHL_ERR["msg"]) else "")}); continue
            e = m[0]
            side = "home" if e["team"] == h else "away"
            props.append({"player": e["name"], "pid": e["id"], "odds": pr["odds"], "gid": gi,
                          "team": e["team"], "opp": a if side == "home" else h,
                          "opp_side": "away" if side == "home" else "home"})
    return games, props, skipped

# ── NFL ──
_NFLV_ABBR = {"WSH": "WAS", "LAR": "LA", "JAC": "JAX"}
NFL_ABBR_BY_NAME = {_norm(n): _NFLV_ABBR.get(a, a) for a, n in NFL_TEAMS_MAP.items()}

def _nfl_abbr(name):
    n = _norm(name)
    if n in NFL_ABBR_BY_NAME: return NFL_ABBR_BY_NAME[n]
    for k, a in NFL_ABBR_BY_NAME.items():
        if k.split()[-1] == n.split()[-1]: return a
    return None

def _nfl_players():
    def go():
        cur, prior, _p2 = _nfl_years()
        idx = {}
        for yr in (prior, cur):   # later season overwrites team
            for r in _nfl_rows(yr):
                if r["position"] not in ("RB", "WR", "TE", "FB"): continue
                k = _norm(r["player_display_name"])
                lst = idx.setdefault(k, {})
                lst[r["player_id"]] = {"id": r["player_id"], "name": r["player_display_name"],
                                       "pos": r["position"], "team": r["team"]}
        return {k: list(v.values()) for k, v in idx.items()}
    return _big("nflplayers", 3*3600, go)

def resolve_nfl(fetched):
    idx = _nfl_players()
    games, props, skipped = [], [], []
    for ev, t, plist, err in fetched:
        h, a = _nfl_abbr(ev["home_team"]), _nfl_abbr(ev["away_team"])
        if not h or not a:
            skipped.append({"player": f'{ev["away_team"]} @ {ev["home_team"]}', "reason": "team not recognized"}); continue
        gi = len(games)
        games.append({"id": ev["id"], "label": f"{a} @ {h}", "time": ev["commence_time"],
                      "home": h, "away": a, "starter": {"home": None, "away": None}})
        for pr in plist:
            m = [e for e in _find_name(idx, pr["player"]) if e["team"] in (h, a)]
            if not m:
                skipped.append({"player": pr["player"], "reason": "not an RB/WR/TE with NFL stats (QBs are skipped)"}); continue
            e = m[0]
            props.append({"player": e["name"], "pid": e["id"], "odds": pr["odds"], "gid": gi,
                          "pos": e["pos"], "team": e["team"], "opp": a if e["team"] == h else h,
                          "opp_side": "away" if e["team"] == h else "home"})
    return games, props, skipped

RESOLVERS = {"mlb": resolve_mlb, "nhl": resolve_nhl, "nfl": resolve_nfl}

@app.route("/slate/<sport>")
def slate(sport):
    sport = sport.lower()
    if sport not in SLATE_CFG:
        return jsonify({"error": "sport must be mlb, nhl or nfl"}), 400
    day = request.args.get("day", "today")
    if day not in ("today", "3d", "7d"): day = "today"
    ck = f"{sport}:{day}"
    hit = _SLATE_CACHE.get(ck)
    if hit and time.time() - hit[0] < 600 and not request.args.get("refresh"):
        out = dict(hit[1]); out["cached"] = True
        return jsonify(out)
    try:
        fetched = _fetch_props(sport, day)
        games, props, skipped = RESOLVERS[sport](fetched)
        for ev, t, plist, err in fetched:
            if err: skipped.append({"player": f'{ev["away_team"]} @ {ev["home_team"]}', "reason": "odds fetch failed: " + err[:80]})
        props.sort(key=lambda p: p["odds"])
        out = {"sport": sport, "day": day, "games": games, "props": props, "skipped": skipped,
               "fetched_at": datetime.now(CT).strftime("%b %d, %I:%M %p CT"),
               "credits_remaining": _ODDS_META["remaining"], "cached": False}
        _SLATE_CACHE[ck] = (time.time(), out)
        return jsonify(out)
    except Exception as e:
        return jsonify({"error": str(e)}), 502


# ═══════════════════════════════════════════════════════════════
# RESULT SETTLEMENT for the Tracker (did the player score?)
# ═══════════════════════════════════════════════════════════════
import datetime as _dtm
_MIN_AGE_H  = {"mlb": 4.0, "nhl": 3.3, "nfl": 3.5}   # a "loss" is only called this long after the start
_VOID_AGE_H = 18.0                                     # no stats this long after the game → void (didn't play)

def _nfl_week_for(date_str):
    d = _dtm.date.fromisoformat(date_str)
    season = d.year if d.month >= 8 else d.year - 1
    sep1 = _dtm.date(season, 9, 1)
    labor = sep1 + _dtm.timedelta(days=(0 - sep1.weekday()) % 7)      # first Monday of September
    week1_thu = labor + _dtm.timedelta(days=3)
    return season, (d - week1_thu).days // 7 + 1

def _hit_mlb(pid, date):
    d = mlb(f"/people/{pid}/stats", {"stats": "gameLog", "group": "hitting", "season": date[:4]})
    sp = [x for st in d.get("stats", []) for x in st.get("splits", []) if x.get("date") == date]
    if not sp: return None
    hr = sum(int(x.get("stat", {}).get("homeRuns", 0) or 0) for x in sp)
    return hr, f"{hr} HR"

def _hit_nhl(pid, date):
    rows = []
    try:
        d = nhl_rest("https://api.nhle.com/stats/rest/en/skater/summary", {
            "isAggregate": "false", "isGame": "true", "limit": -1,
            "cayenneExp": f'playerId={pid} and gameDate>="{date}" and gameDate<="{date} 23:59:59" and gameTypeId=2'})
        rows = d.get("data", [])
    except Exception:
        rows = []
    if rows:
        g = sum(int(r.get("goals", 0) or 0) for r in rows)
        return g, f"{g} G"
    try:   # fallback source
        y = int(date[:4]); mo = int(date[5:7])
        sid = (y if mo >= 10 else y - 1) * 10000 + ((y if mo >= 10 else y - 1) + 1)
        d = nhl_get(f"https://api-web.nhle.com/v1/player/{pid}/game-log/{sid}/2")
        gl = [x for x in d.get("gameLog", []) if x.get("gameDate") == date]
        if gl:
            g = sum(int(x.get("goals", 0) or 0) for x in gl)
            return g, f"{g} G"
    except Exception:
        pass
    return None

def _hit_nfl(pid, date):
    season, week = _nfl_week_for(date)
    rows = [r for r in _nfl_rows(season) if r["player_id"] == pid and r["week"] == str(week)]
    if not rows: return None
    td = sum(_f(r["rushing_tds"]) + _f(r["receiving_tds"]) for r in rows)
    return td, f"{int(td)} TD"

def _settle_one(it):
    sport, pid, date = it.get("sport"), it.get("pid"), it.get("date")
    try:
        t = datetime.fromisoformat(it["time"].replace("Z", "+00:00"))
        age_h = (datetime.now(timezone.utc) - t).total_seconds() / 3600
        if age_h < 0: return {"status": "pending", "detail": "game hasn't started"}
        fn = {"mlb": _hit_mlb, "nhl": _hit_nhl, "nfl": _hit_nfl}[sport]
        r = fn(pid, date)
        if r is None and sport == "nfl" and age_h < 36:
            _NFL_CACHE.pop(_get_nfl_season(), None); _NFL_CACHE.pop(_get_nfl_season() - 1, None)
        if r is not None:
            n, detail = r
            if n > 0: return {"status": "win", "detail": detail}
            if age_h >= _MIN_AGE_H[sport]: return {"status": "loss", "detail": detail}
            return {"status": "pending", "detail": "game in progress"}
        if age_h >= (_VOID_AGE_H if sport != "nfl" else 40):
            return {"status": "void", "detail": "no stats found — likely didn't play"}
        return {"status": "pending", "detail": "waiting for stats"}
    except Exception as e:
        return {"status": "pending", "detail": "lookup failed: " + str(e)[:60]}

@app.route("/results", methods=["POST"])
def results():
    items = (request.get_json(silent=True) or {}).get("items", [])[:150]
    if _NFL_CACHE:   # fresh NFL feed for settlement
        for k in list(_NFL_CACHE):
            if time.time() - _NFL_CACHE[k][0] > 900: _NFL_CACHE.pop(k, None)
    with ThreadPoolExecutor(max_workers=6) as ex:
        out = list(ex.map(_settle_one, items))
    return jsonify({"results": {it["id"]: r for it, r in zip(items, out)}})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n⚾  HR Backend running on port {port}\n")
    app.run(host="0.0.0.0", port=port, debug=False)
