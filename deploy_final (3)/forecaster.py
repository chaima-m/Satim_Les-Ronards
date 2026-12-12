"""SATIM Transaction Forecast: one module used by BOTH the notebook and the backend.

Models : weekly baseline, time series (dynamic harmonic regression + AR errors),
         CatBoost, and a 50/50 blend.
Alerts : probability that volume reaches the threshold, not "median forecast >= threshold".
"""
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from catboost import CatBoostRegressor

HOUR = pd.Timedelta(hours=1)
MAX_H = 720
LEADS = (1, 24, 168, 720)                      # lead groups: <=1, <=24, <=168, <=720
AR_LEADS = (1, 2, 3, 6, 12, 24, 48, 168, 336, 720)
MODELS = ("baseline", "timeseries", "catboost", "blend")
PRE_EVENT_HOURS = 72                           # lead-up effect before an event
MASKED_LABELS = {"incident_baisse", "maintenance", "pic_inexplique", "pic_evenement", "baisse_evenement"}
SEED = 42


# ---------------------------------------------------------------- helpers
def norm(x):
    if x is None or (np.isscalar(x) and pd.isna(x)):
        return ""
    s = unicodedata.normalize("NFKD", str(x))
    return "".join(c for c in s if not unicodedata.combining(c)).strip().lower()


def tokens(x):
    return set(filter(None, (norm(v) for v in re.split(r"[,;|/+]", norm(x)))))


def slug(x):
    return re.sub(r"[^a-z0-9]+", "_", norm(x)).strip("_")


def local_time(x):
    if x is None or pd.isna(x) or not str(x).strip():
        return pd.NaT
    t = pd.Timestamp(x)
    if t.tzinfo is not None:
        t = t.tz_convert("Africa/Algiers").tz_localize(None)
    return t


def lead_group(h):
    return np.searchsorted(np.asarray(LEADS), np.asarray(h), side="left")


# ---------------------------------------------------------------- events
EVENT_COLS = ["event_id", "title", "source", "category", "start", "end", "known",
              "bank_id", "channels", "regions", "strength", "private"]
IMPACT = {"faible": 1, "moyen": 2, "moyenne": 2, "eleve": 3, "elevee": 3, "fort": 3}


def make_event(event_id, title, category, start, end, channels="", impact="moyen",
               bank_id=None, source="dec", scope="", confidence=1.0,
               known=None, private=False):
    """One normalised event. The backend calls this for every approved DB row."""
    start, end = local_time(start), local_time(end)
    if pd.isna(start) or pd.isna(end) or end < start:
        raise ValueError(f"Invalid event dates: {event_id}")
    if end == end.floor("h"):
        end = end + HOUR                       # an end of 23:00 includes the 23h bucket
    regions = tokens(scope) & {"centre", "est", "ouest", "sud"}
    return dict(event_id=str(event_id), title=str(title), source=source,
                category=slug(category), start=start, end=end,
                known=pd.NaT if known is None else local_time(known),
                bank_id=bank_id, channels=sorted(tokens(channels)),
                regions=sorted(regions),
                strength=IMPACT.get(norm(impact), 2) * float(confidence),
                private=bool(private))


def build_events(calendar, declared):
    """Status rules: calendar confirme/estime are used, propose is ignored.
    Declared: approuve is used; organisation_uniquement (own bank only) is used
    unless rejected."""
    rows = []
    for e in calendar.itertuples(index=False):
        if norm(e.validation_status) not in {"confirme", "estime"}:
            continue
        conf = 1.0 if pd.isna(e.confidence_level) else e.confidence_level
        # The national calendar is public, so it is known in advance.
        rows.append(make_event(
            e.event_id, e.title, e.category, e.start_datetime, e.end_datetime,
            e.channels_concerned, e.expected_impact, None, "cal", e.scope, conf))
    for e in declared.itertuples(index=False):
        status = norm(e.validation_status)
        private = norm(e.visibility) == "organisation_uniquement"
        if not (status == "approuve" or (private and status != "rejete")):
            continue
        known = local_time(e.validated_at)
        if pd.isna(known):
            known = local_time(e.declared_at)
        rows.append(make_event(
            e.declared_event_id, e.title, e.event_type, e.start_datetime,
            e.end_datetime, e.channels_concerned, e.declared_impact, e.bank_id,
            "dec", "", 1.0, known, private))
    return pd.DataFrame(rows, columns=EVENT_COLS)


# ---------------------------------------------------------------- data
class Data:
    """Y has one row per bank x channel, then one 'ALL' total row per bank."""

    def __init__(self, series, Y, T0, banks, regions, capacity, launch):
        self.series = series.reset_index(drop=True)      # bank_id, channel
        self.Y = Y
        self.T0 = pd.Timestamp(T0)
        self.banks = list(banks)
        self.regions = regions
        self.capacity = capacity
        self.launch = np.asarray(launch, dtype=int)      # first valid hour per channel row
        self.NS = len(self.series)
        self.NT = Y.shape[1]
        self.members = {b: np.where(self.series.bank_id.to_numpy() == b)[0] for b in self.banks}
        self.mask = np.zeros_like(Y, dtype=bool)         # anomalies hidden from training

    def hour(self, t):
        return int((local_time(t) - self.T0) // HOUR)

    def time(self, ids):
        return self.T0 + pd.to_timedelta(np.asarray(ids), unit="h")

    def row_info(self, r):
        if r < self.NS:
            return self.series.bank_id[r], self.series.channel[r]
        return self.banks[r - self.NS], "ALL"

    def apply_labels(self, labels):
        self.mask[:] = False
        for e in labels.itertuples(index=False):
            if norm(e.label_type) not in MASKED_LABELS:
                continue
            a = max(self.hour(e.start_datetime), 0)
            b = min(self.hour(e.end_datetime) + 1, self.NT)
            bank = None if norm(e.bank_id) == "" else e.bank_id
            ch = norm(e.channel)
            for r in range(len(self.Y)):
                rb, rc = self.row_info(r)
                if (bank is None or rb == bank) and (
                        ch in {"", "all", "tous", "*"} or rc == "ALL" or norm(rc) == ch):
                    self.mask[r, a:b] = True

    def clean(self):
        return np.where(self.mask, np.nan, self.Y)


def load_data(data_dir):
    data_dir = Path(data_dir)
    read = lambda n: pd.read_csv(data_dir / n, encoding="utf-8-sig")
    tx, banks = read("transactions_hourly_train.csv"), read("banks.csv").set_index("bank_id")
    input_rows = len(tx)
    raw = tx["timestamp_hour"].astype("string").str.strip()
    timestamps = pd.to_datetime(raw, format="ISO8601", utc=True, errors="coerce")
    invalid = timestamps.isna()
    audit = tx.loc[invalid].copy()
    audit.insert(0, "input_record_number", audit.index + 1)
    audit_path = data_dir / "invalid_transaction_timestamps.csv"
    audit.to_csv(audit_path, index=False)
    if invalid.any():
        print(f"Excluded {invalid.sum()} of {input_rows} transaction records with "
              f"unusable timestamps. Review their original values in {audit_path}.")
    tx = tx.loc[~invalid].copy()
    if tx.empty:
        raise ValueError("No usable transaction timestamps. Review " + str(audit_path))
    tx["ts"] = timestamps.loc[~invalid].dt.tz_convert("Africa/Algiers").dt.tz_localize(None)
    tx["y"] = pd.to_numeric(tx.tx_count, errors="coerce")

    key = ["bank_id", "channel", "tx_type", "ts"]
    report = {"rows": input_rows, "usable_timestamp_rows": len(tx),
              "invalid_timestamp_rows": int(invalid.sum()),
              "duplicate_rows": int(tx.duplicated(key).sum()),
              "missing_counts": int(tx.y.isna().sum()),
              "conflicting_duplicates": int((tx.groupby(key).y.nunique() > 1).sum())}
    # Keep the largest non-missing value of duplicated exports.
    tx = tx.sort_values("y", na_position="first").drop_duplicates(key, keep="last")

    # Sum transaction types. If one type is missing, the channel hour is missing.
    ch = tx.groupby(["bank_id", "channel", "ts"]).y.agg(
        lambda s: s.sum(min_count=len(s))).reset_index()
    series = ch[["bank_id", "channel"]].drop_duplicates().reset_index(drop=True)
    T0, T1 = tx.ts.min(), tx.ts.max()
    NT = int((T1 - T0) // HOUR) + 1
    ids = list(series.bank_id.unique())
    Y = np.full((len(series) + len(ids), NT), np.nan, dtype="float64")
    launch = []
    for r, s in series.iterrows():
        g = ch[(ch.bank_id == s.bank_id) & (ch.channel == s.channel)]
        t = ((g.ts - T0) // HOUR).to_numpy()
        Y[r, t] = g.y.to_numpy()
        col = f"launch_{s.channel}"
        d = local_time(banks.at[s.bank_id, col]) if col in banks.columns else pd.NaT
        first = int(t.min()) if pd.isna(d) else max(int((d - T0) // HOUR), 0)
        Y[r, :min(first, NT)] = np.nan         # no volume exists before launch
        launch.append(first)
    for k, b in enumerate(ids):
        rows = np.where(series.bank_id.to_numpy() == b)[0]
        before = np.arange(NT)[None, :] < np.asarray(launch)[rows][:, None]
        part = np.where(before, 0, Y[rows])
        Y[len(series) + k] = np.where(before.all(0), np.nan, part.sum(0))
    regions = {b: tokens(banks.at[b, "primary_regions"]) for b in ids}
    capacity = {b: float(banks.at[b, "capacity_tx_per_hour"]) for b in ids}
    return Data(series, Y, T0, ids, regions, capacity, launch), report


# ---------------------------------------------------------------- features
def applies_to(data, e):
    """Which bank x channel series an event concerns."""
    bank_of = data.series.bank_id.to_numpy()
    applies = np.ones(data.NS, dtype=bool)
    if isinstance(e.bank_id, str) and e.bank_id:
        applies &= bank_of == e.bank_id
    if e.channels and not set(e.channels) & {"all", "tous", "tout", "*"}:
        applies &= np.isin(np.array([norm(c) for c in data.series.channel]), e.channels)
    if e.regions:
        applies &= np.array([bool(set(e.regions) & data.regions[b]) for b in bank_of])
    return applies


def past_effects(data, events, cutoff):
    """Typical log(volume / usual) during past events, per category and channel.
    Only hours before `cutoff` are used. "*" is the fallback for a new category."""
    C = data.clean()
    seen = {}
    for e in events.itertuples(index=False):
        a = max(int((e.start - data.T0) // HOUR), 0)
        b = min(int(np.ceil((e.end - data.T0) / HOUR)), cutoff)
        if b <= a:
            continue
        t = np.arange(a, b)
        for s in np.where(applies_to(data, e))[0]:
            row = np.full(len(t), s)
            r = np.log1p(lag_values(C, row, t)) - np.log1p(usual_level(data, row, t))
            r = r[np.isfinite(r)]
            channel = data.series.channel[s]
            for cat in (e.category, "*"):
                seen.setdefault(f"{cat}|{channel}", []).extend(r)
    # Shrink toward zero when there is little evidence.
    return {k: float(np.median(v) * len(v) / (len(v) + 24)) for k, v in seen.items() if v}


class EventFeatures:
    def __init__(self, categories, effects=None):
        self.categories = list(categories)
        self.effects = effects or {}
        self.names = (["cal_any", "dec_any", "pre_any", "ramadan", "past_effect"]
                      + [f"cat_{c}" for c in self.categories]
                      + [f"pre_{c}" for c in self.categories])

    def build(self, data, events, sid, target, origin=None):
        """origin=None means every event in the table is known (live platform).
        In backtests pass the forecast origin to avoid leaking late events."""
        out = {n: np.zeros(len(sid), dtype="float32") for n in self.names}
        order = np.argsort(target, kind="stable")
        st = target[order]
        for e in events.itertuples(index=False):
            applies = applies_to(data, e)
            if not applies.any():
                continue
            a = (e.start - data.T0) / HOUR
            b = (e.end - data.T0) / HOUR
            known = -np.inf if pd.isna(e.known) else (e.known - data.T0) / HOUR
            lo, hi = np.searchsorted(st, [np.floor(a) - PRE_EVENT_HOURS, np.ceil(b)])
            ix = order[lo:hi]
            ix = ix[applies[sid[ix]]]
            if origin is not None:
                ix = ix[origin[ix] + 1 >= known]
            if not len(ix):
                continue
            t = target[ix]
            during = ix[(t + 1 > a) & (t < b)]
            before = ix[(t + 1 <= a)]
            any_name = "cal_any" if e.source == "cal" else "dec_any"
            names = [any_name]
            if e.category in self.categories:
                names.append(f"cat_{e.category}")
            if "ramadan" in e.category or "ramadan" in norm(e.title):
                names.append("ramadan")
            for n in names:
                out[n][during] = np.maximum(out[n][during], e.strength)
            effect = np.array([self.effects.get(f"{e.category}|{c}",
                               self.effects.get(f"*|{c}", 0.0))
                               for c in data.series.channel], dtype="float32")[sid[during]]
            current = out["past_effect"][during]
            out["past_effect"][during] = np.where(np.abs(effect) > np.abs(current), effect, current)
            for n in ["pre_any"] + ([f"pre_{e.category}"] if e.category in self.categories else []):
                out[n][before] = np.maximum(out[n][before], e.strength)
        return pd.DataFrame(out)


def lag_values(M, row, hours):
    out = np.full(len(row), np.nan)
    ok = (hours >= 0) & (hours < M.shape[1])
    out[ok] = M[row[ok], hours[ok]]
    return out


def usual_level(data, row, target):
    """Normal volume used to DEFINE a peak: same hour of week, weeks 5 to 12 before.
    All of these are older than 720h, so the threshold is identical at every horizon."""
    C = data.clean()
    lags = np.column_stack([lag_values(C, row, target - 168 * k) for k in range(5, 13)])
    enough = np.isfinite(lags).sum(1) >= 3
    out = np.full(len(row), np.nan)
    if enough.any():
        out[enough] = np.nanmedian(lags[enough], axis=1)
    return out


# ---------------------------------------------------------------- model 1: time series
class TimeSeriesModel:
    """Dynamic harmonic regression: log volume = hour-of-week + day-of-month +
    annual cycle + trend + events, followed by an autoregression on the errors."""

    def __init__(self, ev, coef=None, ar=None):
        self.ev, self.coef, self.ar = ev, coef, ar

    def design(self, data, events, sid, target, origin):
        dates = data.time(target)
        n = len(target)
        how = np.zeros((n, 168)); how[np.arange(n), dates.dayofweek * 24 + dates.hour] = 1
        dom = np.zeros((n, 31)); dom[np.arange(n), dates.day - 1] = 1
        yr = 2 * np.pi * dates.dayofyear.to_numpy() / 365.25
        season = np.column_stack([np.sin(yr), np.cos(yr), np.sin(2 * yr), np.cos(2 * yr),
                                  target / 8760.0, np.ones(n)])
        E = self.ev.build(data, events, sid, target, origin)
        ram = np.zeros((n, 24)); ram[np.arange(n), dates.hour] = (E["ramadan"].to_numpy() > 0)
        return np.hstack([how, dom, season, E.to_numpy() / 3.0, ram])

    @staticmethod
    def ar_inputs(R, last):
        """last error, mean of the last 24h and of the last 168h (R = one series)."""
        valid = np.isfinite(R)
        csum = np.concatenate([[0], np.cumsum(np.where(valid, R, 0))])
        cnt = np.concatenate([[0], np.cumsum(valid)])
        def mean(w):
            hi = np.clip(last + 1, 0, len(R)); lo = np.clip(last + 1 - w, 0, len(R))
            return (csum[hi] - csum[lo]) / np.maximum(cnt[hi] - cnt[lo], 1)
        point = np.where((last >= 0) & (last < len(R)), R[np.clip(last, 0, len(R) - 1)], np.nan)
        return np.column_stack([np.nan_to_num(point), mean(24), mean(168)])

    def residuals(self, data, events, s):
        t = np.arange(data.NT)
        X = self.design(data, events, np.full(data.NT, s), t, t)
        return np.log1p(data.clean()[s]) - X @ self.coef[s]

    def fit(self, data, events, cutoff):
        C = data.clean()
        p = None
        self.coef, self.ar = [], []
        for s in range(data.NS):
            t = np.arange(data.launch[s], cutoff)
            t = t[np.isfinite(C[s, t])] if len(t) else t
            X = self.design(data, events, np.full(len(t), s), t, t) if len(t) else None
            if X is None or len(t) < 336:
                self.coef.append(None); self.ar.append(None); continue
            p = X.shape[1]
            penalty = np.eye(p) * 3.0
            self.coef.append(np.linalg.solve(X.T @ X + penalty, X.T @ np.log1p(C[s, t])))
            self.ar.append(None)
        p = p or next(len(c) for c in self.coef if c is not None)
        for s in range(data.NS):
            if self.coef[s] is None:
                self.coef[s] = np.zeros(p); self.ar[s] = np.zeros((len(AR_LEADS), 3)); continue
            R = self.residuals(data, events, s)
            R[cutoff:] = np.nan
            phis = []
            for h in AR_LEADS:
                t = np.arange(h, cutoff)
                t = t[np.isfinite(R[t])]
                if len(t) < 200:
                    phis.append(np.zeros(3)); continue
                A = self.ar_inputs(R, t - h)
                phis.append(np.linalg.solve(A.T @ A + 5 * np.eye(3), A.T @ R[t]))
            self.ar[s] = np.array(phis)
        self.coef, self.ar = np.array(self.coef), np.array(self.ar)
        return self

    def predict(self, data, events, sid, target, h, knowledge=True):
        origin = target - h
        out = np.zeros(len(sid))
        for s in np.unique(sid):
            ix = np.where(sid == s)[0]
            X = self.design(data, events, sid[ix], target[ix],
                            origin[ix] if knowledge else None)
            R = self.residuals(data, events, s)
            A = self.ar_inputs(R, origin[ix])
            k = np.searchsorted(AR_LEADS, h[ix], side="left")
            out[ix] = X @ self.coef[s] + (A * self.ar[s][k]).sum(1)
        return np.expm1(np.clip(out, 0, 20))


# ---------------------------------------------------------------- model 2: CatBoost
def ml_features(data, ev, events, sid, target, h, knowledge=True):
    C = data.clean()
    origin = target - h
    first = 168 * ((h + 167) // 168)
    weeks = np.column_stack([lag_values(C, sid, target - first - 168 * k) for k in range(4)])
    typical = np.nanmedian(C[:data.NS], axis=1)
    base = typical[sid].astype(float)
    ok = np.isfinite(weeks).any(1)
    base[ok] = np.nanmedian(weeks[ok], axis=1)
    lb = np.log1p(base)
    dates = data.time(target)
    X = pd.DataFrame({
        "bank_id": data.series.bank_id.to_numpy()[sid],
        "channel": data.series.channel.to_numpy()[sid],
        "horizon": h, "hour": dates.hour, "dow": dates.dayofweek,
        "day": dates.day, "month": dates.month,
        "to_month_end": dates.days_in_month - dates.day,
        "log_base": lb,
        "last_week": np.log1p(weeks[:, 0]) - lb,
        "latest": np.log1p(lag_values(C, sid, origin)) - np.log1p(lag_values(C, sid, origin - 168)),
    })
    for w in (6, 24, 168):
        steps = range(0, w, max(1, w // 24))
        num = np.zeros(len(sid)); den = np.zeros(len(sid))
        for j in steps:
            a = lag_values(C, sid, origin - j)
            b = lag_values(C, sid, origin - j - 168)
            good = np.isfinite(a) & np.isfinite(b)
            num[good] += a[good]; den[good] += b[good]
        X[f"momentum_{w}h"] = np.log((num + 1) / (den + 1))
    E = ev.build(data, events, sid, target, origin if knowledge else None)
    return pd.concat([X, E], axis=1), base


class CatBoostModel:
    """Four direct CatBoost models, one for each forecast horizon.

    A separate model is trained for +1h, +24h, +168h and +720h.
    This avoids asking one pooled model to learn very different lead-time dynamics.
    """

    def __init__(self, ev, model=None):
        self.ev = ev
        self.models = {} if model is None else model

    def fit(self, data, events, cutoff, cases=1800, iterations=700):
        rng = np.random.default_rng(SEED)
        C = data.clean()
        self.models = {}

        for horizon in LEADS:
            # Targets must be far enough into the history for all lag features
            # and must be strictly before the training cutoff.
            first_target = max(8 * 168, int(horizon))
            pool = np.arange(first_target, cutoff)
            if len(pool) == 0:
                raise ValueError(
                    f"Not enough history to train the direct {horizon}h model."
                )

            chosen = rng.choice(pool, min(cases, len(pool)), replace=False)
            sid = np.tile(np.arange(data.NS), len(chosen))
            target_time = np.repeat(chosen, data.NS)
            h = np.full(len(target_time), int(horizon), dtype=int)

            y = C[sid, target_time]
            good = np.isfinite(y)
            X, base = ml_features(
                data, self.ev, events, sid[good], target_time[good], h[good]
            )
            residual_target = np.log1p(y[good]) - np.log1p(base)

            # Give more importance to observations that represent peak-like increases.
            usual_train = usual_level(data, sid[good], target_time[good])

            peak_like = (
                np.isfinite(usual_train)
                & (y[good] >= 1.30 * usual_train)
            )

            weight = np.sqrt(base + 1.0)

            # Increase the importance of peak-like observations.
            weight *= np.where(peak_like, 2.0, 1.0)

            weight = weight / max(weight.mean(), 1e-8)

            model = CatBoostRegressor(
                loss_function="Quantile:alpha=0.60",
                iterations=iterations,
                depth=7,
                learning_rate=0.05,
                l2_leaf_reg=5,
                random_seed=SEED + int(horizon),
                verbose=False,
                allow_writing_files=False
            )
            model.fit(
                X,
                residual_target,
                sample_weight=weight,
                cat_features=["bank_id", "channel"]
            )
            self.models[int(horizon)] = model
            print(
                f"  direct CatBoost +{horizon}h: "
                f"{len(chosen):,} target times, {int(good.sum()):,} training rows"
            )

        return self

    def predict(self, data, events, sid, target, h, knowledge=True):
        # Route each requested lead to its matching direct model.
        h = np.asarray(h, dtype=int)
        pred = np.zeros(len(sid), dtype=float)
        base_all = np.zeros(len(sid), dtype=float)

        group = np.searchsorted(np.asarray(LEADS), h, side="left")
        for g, horizon in enumerate(LEADS):
            ix = np.where(group == g)[0]
            if len(ix) == 0:
                continue
            X, base = ml_features(
                data, self.ev, events, sid[ix], target[ix], h[ix], knowledge
            )
            residual = self.models[int(horizon)].predict(X)
            pred[ix] = np.maximum(
                0.0, np.expm1(np.log1p(base) + residual)
            )
            base_all[ix] = base

        return pred, base_all


# ---------------------------------------------------------------- forecaster
class Forecaster:
    def __init__(self, data, events):
        self.data = data
        cats = sorted(set(events.category))
        self.ev = EventFeatures(cats)
        self.ts = TimeSeriesModel(self.ev)
        self.cb = CatBoostModel(self.ev)
        self.picks = {g: "catboost" for g in range(4)}   # best model per lead group
        self.residuals = {}                         # (row, lead_group) -> sorted log errors
        self.tau = {g: 0.35 for g in range(4)}      # alert probability cut per lead group
        self.floor = None

    def fit(self, events, cutoff, **cb_kwargs):
        cutoff = min(self.data.hour(cutoff), self.data.NT)
        self.ev.effects = past_effects(self.data, events, cutoff)
        self.ts.fit(self.data, events, cutoff)
        self.cb.fit(self.data, events, cutoff, **cb_kwargs)
        hist = self.data.clean()[:, max(0, cutoff - 8 * 168):cutoff]
        # Minimum excess over usual, so tiny night volumes do not raise alerts.
        self.floor = np.nan_to_num(0.08 * np.nanpercentile(hist, 95, axis=1))
        return self

    def all_models(self, events, targets, leads, knowledge=True, bank_id=None):
        """Long table: every bank x channel row plus bank totals, for every model."""
        d = self.data
        rows = np.arange(d.NS) if bank_id is None else d.members[bank_id]
        sid = np.tile(rows, len(targets))
        t = np.repeat(targets, len(rows)); h = np.repeat(leads, len(rows))
        live = t >= d.launch[sid]
        cb, base = self.cb.predict(d, events, sid, t, h, knowledge)
        ts = self.ts.predict(d, events, sid, t, h, knowledge)
        out = pd.DataFrame({"row": sid, "t": t, "h": h, "baseline": base,
                            "timeseries": ts, "catboost": cb, "blend": (ts + cb) / 2})
        out.loc[~live, list(MODELS)] = 0.0
        bank_index = {b: d.NS + k for k, b in enumerate(d.banks)}
        total = out.assign(row=d.series.bank_id.map(bank_index).to_numpy()[sid]) \
                   .groupby(["row", "t", "h"], as_index=False)[list(MODELS)].sum()
        out = pd.concat([out[live], total], ignore_index=True)
        info = [d.row_info(r) for r in range(len(d.Y))]
        out["bank_id"] = [info[r][0] for r in out.row]
        out["channel"] = [info[r][1] for r in out.row]
        picked = np.array([self.picks[int(g)] for g in lead_group(out.h)])
        out["selected"] = out.catboost
        for m in MODELS:
            out.loc[picked == m, "selected"] = out.loc[picked == m, m]
        out["y"] = lag_values(d.Y, out.row.to_numpy(), out.t.to_numpy())
        out["usual"] = usual_level(d, out.row.to_numpy(), out.t.to_numpy())
        out["target_time"] = d.time(out.t)
        return out

    def backtest(self, events, start, stop, leads=LEADS, step=1):
        t = np.arange(self.data.hour(start), min(self.data.hour(stop), self.data.NT), step)
        return self.all_models(events, np.tile(t, len(leads)), np.repeat(leads, len(t)))

    def rolling(self, events, months, **cb_kwargs):
        """Retrain before each month, then forecast that month (like production)."""
        parts = []
        for m in months:
            start = pd.Timestamp(m)
            self.fit(events, start, **cb_kwargs)
            parts.append(self.backtest(events, start, start + pd.offsets.MonthBegin(1)))
            print("done:", m)
        return pd.concat(parts, ignore_index=True)

    def apply_picks(self, table):
        """Rebuild the 'selected' column after self.picks changes."""
        picked = np.array([self.picks[int(g)] for g in lead_group(table.h)])
        out = table.copy()
        for m in MODELS:
            out.loc[picked == m, "selected"] = out.loc[picked == m, m]
        return out

    # ---- uncertainty and alert probability
    def threshold(self, row, bank, usual, rise_pct=30.0, absolute=None):
        """Percentage rise over usual, or an absolute number (bank totals only),
        whichever is reached first."""
        limit = np.maximum(usual * (1 + rise_pct / 100), usual + self.floor[row])
        limit = np.where(usual > 0, limit, np.nan)
        if absolute:
            a = np.array([absolute.get(b, np.nan) for b in bank], dtype=float)
            a = np.where(row >= self.data.NS, a, np.nan)
            limit = np.fmin(limit, a)
        return limit

    def calibrate(self, table, rise_pct=30.0):
        """Learn error distributions and the alert probability cut on a period
        that was used neither for training nor for the final test."""
        pred = table["selected"].to_numpy()
        err = np.log1p(table.y.to_numpy()) - np.log1p(pred)
        g = lead_group(table.h)
        self.residuals = {}
        for (r, k), ix in pd.DataFrame({"r": table.row, "g": g}).groupby(["r", "g"]).indices.items():
            e = err[ix]
            self.residuals[(int(r), int(k))] = np.sort(e[np.isfinite(e)])
        scored = self.score_rows(table, rise_pct)
        for k in range(4):
            s = scored[(lead_group(scored.h) == k) & scored.y.notna() & scored.threshold.notna()]
            real = s.y >= s.threshold
            best = (-1, 0.35)
            for tau in np.arange(0.10, 0.96, 0.025):
                alert = s.probability >= tau
                tp = (alert & real).sum()
                f1 = 2 * tp / max(alert.sum() + real.sum(), 1)
                if f1 > best[0]:
                    best = (f1, float(round(tau, 3)))
            self.tau[k] = best[1]
        return self

    def score_rows(self, table, rise_pct=30.0, absolute=None):
        out = table.copy()
        row = out.row.to_numpy()
        pred = out["selected"].to_numpy()
        out["forecast"] = pred
        out["threshold"] = self.threshold(row, out.bank_id.to_numpy(), out.usual.to_numpy(),
                                          rise_pct, absolute)
        lower, upper, prob = pred.copy(), pred.copy(), np.zeros(len(out))
        need = np.log1p(out.threshold.to_numpy()) - np.log1p(pred)
        keys = pd.DataFrame({"r": row, "g": lead_group(out.h)})
        for (r, k), ix in keys.groupby(["r", "g"]).indices.items():
            e = self.residuals.get((int(r), int(k)))
            if e is None or not len(e):
                continue
            q10, q90 = np.quantile(e, [0.10, 0.90])
            lower[ix] = np.expm1(np.log1p(pred[ix]) + min(q10, 0))
            upper[ix] = np.expm1(np.log1p(pred[ix]) + max(q90, 0))
            prob[ix] = 1 - np.searchsorted(e, need[ix], side="left") / len(e)
        out["lower"], out["upper"] = np.maximum(lower, 0), upper
        out["probability"] = np.where(np.isfinite(need), prob, 0.0)
        cut = np.array([self.tau[int(k)] for k in lead_group(out.h)])
        out["alert"] = out.probability.to_numpy() >= cut
        return out

    # ---- what the backend calls
    def predict(self, events, bank_id, horizon=168, origin=None,
                rise_pct=30.0, absolute=None, include_private=True):
        """Forecast of one bank, all channels + ALL. `events` is the CURRENT event table,
        so a newly approved event changes the forecast without retraining.
        Replay mode: pass a past `origin` time."""
        d = self.data
        if bank_id not in d.banks:
            raise ValueError("Unknown bank")
        if not 1 <= horizon <= MAX_H:
            raise ValueError("horizon must be 1..720")
        if not include_private:                      # consolidated / central views
            events = events[~events.private.astype(bool)]
        o = d.NT - 1 if origin is None else d.hour(origin)
        leads = np.arange(1, horizon + 1)
        table = self.all_models(events, o + leads, leads, knowledge=False, bank_id=bank_id)
        table = self.score_rows(table, rise_pct, absolute)
        return table[["bank_id", "channel", "h", "target_time", "forecast", "lower", "upper",
                      "usual", "threshold", "probability", "alert", "y"]] \
            .sort_values(["channel", "h"]).reset_index(drop=True)

    def alerts(self, forecast, events):
        """Merge consecutive alert hours into one readable alert."""
        found = []
        for (bank, channel), g in forecast[forecast.alert].groupby(["bank_id", "channel"]):
            g = g.sort_values("h")
            for _, ep in g.groupby((g.h.diff().fillna(1) > 2).cumsum()):
                top = ep.loc[ep.probability.idxmax()]
                rise = 100 * (top.forecast / top.usual - 1) if top.usual > 0 else 0
                start, end = ep.target_time.min(), ep.target_time.max() + HOUR
                near = events[(events.start < end) & (events.end > start)
                              & (events.bank_id.isna() | (events.bank_id == bank))]
                hit = [channel == "ALL" or not len(c) or norm(channel) in c
                       or bool(set(c) & {"all", "tous", "tout", "*"}) for c in near.channels]
                near = near[np.array(hit, dtype=bool)]
                titles = list(near.sort_values("strength", ascending=False).title.head(3))
                prob = float(top.probability)
                priority = ("high" if prob >= 0.7 and rise >= 30 else
                            "medium" if prob >= 0.45 else "low")
                reason = (f"Expected volume peak: forecast {rise:+.0f}% vs usual, "
                          f"{prob:.0%} chance of reaching the threshold.")
                if titles:
                    reason += " Possible link (estimate): " + ", ".join(titles) + "."
                action = "Check monitoring and on-call coverage for this period."
                if channel == "ALL" and ep.upper.max() > self.data.capacity[bank]:
                    action = ("Upper estimate exceeds nominal capacity "
                              f"({self.data.capacity[bank]:.0f} tx/h): ask operations to verify.")
                found.append(dict(bank_id=bank, channel=channel, priority=priority,
                                  start=start, end=end, first_lead_hours=int(ep.h.min()),
                                  peak_forecast=round(float(ep.forecast.max())),
                                  probability=round(prob, 2), reason=reason, action=action))
        cols = ["bank_id", "channel", "priority", "start", "end", "first_lead_hours",
                "peak_forecast", "probability", "reason", "action"]
        return pd.DataFrame(found, columns=cols).sort_values("start").reset_index(drop=True)

    # ---- persistence (no pickle: plain files, safe to deploy)
    def save(self, folder):
        folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
        d = self.data
        for lead, model in self.cb.models.items():
            model.save_model(str(folder / f"catboost_{lead}h.cbm"))
        np.savez_compressed(
            folder / "arrays.npz", Y=d.Y, mask=d.mask, coef=self.ts.coef, ar=self.ts.ar,
            floor=self.floor, launch=d.launch,
            **{f"res_{r}_{g}": e for (r, g), e in self.residuals.items()})
        meta = dict(T0=str(d.T0), series=d.series.to_dict("records"), banks=d.banks,
                    regions={b: sorted(v) for b, v in d.regions.items()},
                    capacity=d.capacity, categories=self.ev.categories, effects=self.ev.effects,
                    picks={str(k): v for k, v in self.picks.items()},
                    tau={str(k): v for k, v in self.tau.items()})
        (folder / "meta.json").write_text(json.dumps(meta, indent=2))
        return folder

    @classmethod
    def load(cls, folder):
        folder = Path(folder)
        meta = json.loads((folder / "meta.json").read_text())
        z = np.load(folder / "arrays.npz")
        data = Data(pd.DataFrame(meta["series"]), z["Y"], meta["T0"], meta["banks"],
                    {b: set(v) for b, v in meta["regions"].items()},
                    meta["capacity"], z["launch"])
        data.mask = z["mask"]
        self = cls(data, pd.DataFrame({"category": meta["categories"]}))
        self.ev.effects = meta["effects"]
        self.ts.coef, self.ts.ar, self.floor = z["coef"], z["ar"], z["floor"]
        self.cb.models = {lead: CatBoostRegressor().load_model(str(folder / f"catboost_{lead}h.cbm"))
                          for lead in LEADS}
        self.picks = {int(k): v for k, v in meta["picks"].items()}
        self.tau = {int(k): v for k, v in meta["tau"].items()}
        for k in z.files:
            if k.startswith("res_"):
                _, r, g = k.split("_")
                self.residuals[(int(r), int(g))] = z[k]
        return self


# ---------------------------------------------------------------- metrics
def metrics(table, pred, alert=None):
    """Forecast error + peak detection. A real peak is y >= threshold."""
    s = table[table.y.notna()]
    y, p = s.y.to_numpy(), s[pred].to_numpy()
    out = {"WAPE": 100 * np.abs(y - p).sum() / max(y.sum(), 1),
           "MAE": np.abs(y - p).mean()}
    if "threshold" in s:
        valid = s.threshold.notna().to_numpy()
        real = valid & (y >= s.threshold.to_numpy())
        a = valid & (p >= s.threshold.to_numpy() if alert is None else s[alert].to_numpy(bool))
        tp, fp, fn = (a & real).sum(), (a & ~real).sum(), (~a & real).sum()
        out.update(peaks=int(real.sum()), caught=int(tp), missed=int(fn), false_alarms=int(fp),
                   recall=100 * tp / max(tp + fn, 1), precision=100 * tp / max(tp + fp, 1),
                   F1=100 * 2 * tp / max(2 * tp + fp + fn, 1),
                   false_alarm_rate=100 * fp / max((valid & ~real).sum(), 1))
    return out
