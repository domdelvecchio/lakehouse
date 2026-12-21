#!/bin/sh
# Uses the credentials Polaris vended for one table (AWS_* and TABLE_LOCATION in env, from
# vend.py) and checks they reach that table's files only.
# Runs in the amazon/aws-cli image on the lakehouse network.
# Usage: vended_scope_check.sh [read-only]
#   read-only: also check that writing inside the table is refused (analyst credentials)
set -u
T=${TABLE_LOCATION%/}
MODE=${1:-}
echo x > /tmp/o
fail=0
if aws s3 ls "$T/metadata/" > /dev/null 2>&1; then echo "ok   list inside the table allowed ($T)"; else echo "FAIL list inside the table denied ($T)"; fail=1; fi
if aws s3 cp /tmp/o s3://lakehouse/lake/silver/intruder.txt --quiet 2> /dev/null; then echo "FAIL write to lake/silver allowed"; fail=1; else echo "ok   write to lake/silver denied"; fi
if aws s3 ls s3://lakehouse/ > /dev/null 2>&1; then echo "FAIL list bucket root allowed"; fail=1; else echo "ok   list bucket root denied"; fi
if [ "$MODE" = read-only ]; then
  if aws s3 cp /tmp/o "$T/data/intruder.txt" --quiet 2> /dev/null; then
    echo "FAIL write inside the table allowed (credentials are not read-only)"; fail=1
  else
    echo "ok   write inside the table denied (read-only credentials)"
  fi
fi
exit $fail
