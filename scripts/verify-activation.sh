#!/bin/bash
set -euo pipefail
variant=${1:?cfs or nest}
cpulist=${2:-0-3}
mkdir -p "$HOME/nest/evidence"
output="$HOME/nest/evidence/activation-$variant.txt"
exec > "$output" 2>&1
uname -a
cat /sys/devices/system/cpu/possible
[ "$(cat /sys/devices/system/cpu/possible)" = "$cpulist" ]
taskset -c "$cpulist" sh -c 'grep Cpus_allowed_list /proc/self/status'
if [ "$variant" = nest ]; then
 sudo mount -t debugfs debugfs /sys/kernel/debug 2>/dev/null || true
 trace=/sys/kernel/debug/tracing
 sudo grep -w reset_expand_mask "$trace/available_filter_functions"
 sudo sh -c "echo 0 > $trace/tracing_on; echo function > $trace/current_tracer; echo reset_expand_mask > $trace/set_ftrace_filter; echo > $trace/trace; echo 1 > $trace/tracing_on"
 taskset -c "$cpulist" sh -c 'sleep 0.1'
 sudo sh -c "echo 0 > $trace/tracing_on; cat $trace/trace"
 sudo grep reset_expand_mask "$trace/trace"
 sudo sh -c "echo nop > $trace/current_tracer; echo > $trace/set_ftrace_filter"
else
 ! sudo grep -w reset_expand_mask /proc/kallsyms
fi
echo ACTIVATION_CHECK_PASSED
