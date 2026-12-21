#!/bin/sh
# Uses the credentials Polaris vended for one table (in AWS_* env) and checks they
# reach that table's files only. Runs in the amazon/aws-cli image on the lakehouse network.
# Usage: vended_scope_check.sh <table-prefix> e.g. lake/bronze/smoke
set -u
T=$1
echo x > /tmp/o
fail=0
if aws s3 ls "s3://lakehouse/$T/metadata/" > /dev/null 2>&1; then echo "ok   list inside $T allowed"; else echo "FAIL list inside $T denied"; fail=1; fi
if aws s3 cp /tmp/o s3://lakehouse/lake/silver/intruder.txt --quiet 2> /dev/null; then echo "FAIL write to lake/silver allowed"; fail=1; else echo "ok   write to lake/silver denied"; fi
if aws s3 ls s3://lakehouse/ > /dev/null 2>&1; then echo "FAIL list bucket root allowed"; fail=1; else echo "ok   list bucket root denied"; fi
exit $fail
