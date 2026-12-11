"""User-operated frozen test block. Never silently replaces failed attempts."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calendar_study.protocol import require_frozen
from calendar_study.runner import prepare_model
from calendar_study.__main__ import main

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",required=True,choices=("qwen3.5-2b","qwen3.5-4b"))
    parser.add_argument("--repeat",required=True,type=int,choices=(1,2,3))
    args=parser.parse_args()
    require_frozen()
    prepare_model(args.model)
    sys.argv=[sys.argv[0],"batch","--split","test","--model",args.model,"--repeat",str(args.repeat)]
    main()
