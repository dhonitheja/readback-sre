"""Offline metric projection primitive; not yet connected to private captures."""
import csv
import io
import math

UNITS=frozenset({"percent","bytes","seconds","milliseconds","count","cores"})
FIELDS=("namespace","series","timestamp","value","unit")

def project_metrics(raw):
    """Return numeric observations and local-only identity mapping.
    Never transmit the mapping. Unknown schemas fail closed.
    """
    if not isinstance(raw,str) or len(raw)>2_000_000:
        raise ValueError("Invalid metric input size")
    reader=csv.DictReader(io.StringIO(raw))
    if reader.fieldnames!=list(FIELDS):
        raise ValueError("Unsupported metric schema")
    series={}
    times={}
    observations=[]
    for row in reader:
        if len(observations)>=10000:
            raise ValueError("Too many metric observations")
        if set(row)!=set(FIELDS) or any(not isinstance(v,str) or not v for v in row.values()):
            raise ValueError("Malformed metric row")
        if row["unit"] not in UNITS:
            raise ValueError("Unsupported metric unit")
        try:
            value=float(row["value"])
        except ValueError:
            raise ValueError("Invalid numeric metric") from None
        if not math.isfinite(value):
            raise ValueError("Nonfinite metric")
        key=(row["namespace"],row["series"])
        alias=series.setdefault(key,"series_"+str(len(series)+1))
        timestamp=times.setdefault(row["timestamp"],"time_"+str(len(times)+1))
        observations.append({"series":alias,"timestamp":timestamp,"value":value,"unit":row["unit"]})
    return observations,{"series":series,"timestamps":times}
