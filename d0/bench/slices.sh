#!/bin/bash
# Prefix slices of the 1M set (the s2.3 slicing mechanism is a line prefix), for the
# largest cold load that fits a 30-second tool call; plus PeTTa 1.1.0 with a larger stack.
set -euo pipefail
cd "$(dirname "$0")/.."
F=data/facts
for n in 150000 200000 250000 400000 500000 700000; do
  s=p$((n/1000))k
  head -n $n $F/s1m-sym-field.metta > $F/$s-sym-field.metta
  mkdir -p $F/$s-sym-field.q && cp $F/s1m-sym-field.q/q0.metta $F/$s-sym-field.q/
done
python3 bench/bench.py --sets p250k,p400k,p500k,p700k --variants sym-field --queries q0 --reps 1
python3 bench/bench.py --engines petta-1.0.4,petta-1.1.0 --sets p150k,p200k,p250k --variants sym-field --queries q0 --reps 3
python3 bench/bench.py --engines petta-1.1.0 --sets p500k,p700k,s1m --variants sym-field --queries q0 --reps 1 --reps-1m 1 --stack 32g --tag=-stack32g
