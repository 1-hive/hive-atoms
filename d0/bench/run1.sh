#!/bin/bash
# Inside an engine container: concatenate fact file + query file (plan s2.1: files
# are concatenated), run the engine once, report wall seconds and peak RSS (KB).
# usage: run1.sh ENGINE FACTS QUERY      ENGINE: petta | cetta | cetta-he
set -u
eng=$1; facts=$2; q=$3
cat "$facts" "$q" > /tmp/run.metta
case $eng in
  petta)    cmd=(swipl --stack_limit=${D0_STACK:-8g} -q -s /opt/PeTTa/src/main.pl -- /tmp/run.metta --silent) ;;
  cetta)    cmd=(/opt/CeTTa/cetta /tmp/run.metta) ;;
  cetta-he) cmd=(/opt/CeTTa/cetta --lang he /tmp/run.metta) ;;
esac
timeout "${D0_TIMEOUT:-600}" /usr/bin/time -f 'D0TIME %e %M' -o /tmp/time "${cmd[@]}" > /tmp/out 2> /tmp/err
rc=$?
echo "D0RC $rc"; cat /tmp/time | tail -1
echo "D0OUT"; head -c 2000000 /tmp/out
echo; echo "D0ERR"; head -c 4000 /tmp/err
