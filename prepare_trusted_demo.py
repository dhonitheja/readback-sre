"""Create a synthetic snapshot only; never reads private captures."""
import argparse
from pathlib import Path
from benchmark_expanded import fixtures

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    payload,digest=fixtures()
    path=args.output.resolve()
    with path.open("xb") as stream:
        stream.write(payload)
    print("Synthetic snapshot created. Configure the API operator environment:")
    escaped=str(path).replace("'","''")
    print("$env:READBACK_TRUSTED_PROJECTION = '"+escaped+"'")
    print("$env:READBACK_TRUSTED_SHA256 = '"+digest+"'")

if __name__=="__main__":
    main()
