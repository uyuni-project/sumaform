#!/bin/sh

USER=$1
PASS=$2

echo "
SELECT '=== ' || COUNT(DISTINCT task.name) || ' ===' AS count
FROM rhnTaskoRun run
JOIN rhnTaskoTemplate template ON template.id = run.template_id
JOIN rhnTaskoBunch bunch ON bunch.id = template.bunch_id
JOIN rhnTaskoTask task ON task.id = template.task_id
WHERE bunch.name = 'mgr-sync-refresh-bunch' AND run.end_time IS NOT NULL
" > /tmp/sync-refresh-query.sql

echo "Waiting for mgr-sync refresh to finish..."

sleep 3
# poll every 2 seconds, for up to 1000 seconds as before
for i in $(seq 500); do
    OUT=$(mgradm support sql /tmp/sync-refresh-query.sql)
    if echo $OUT | grep "=== " >/dev/null && ! echo $OUT | grep "=== 0 ===" >/dev/null; then
        if test -f /root/.mgr-sync ; then
            mgrctl exec "mgr-sync refresh"
        else
            echo -e "$USER\\n$PASS\\n" | mgrctl exec -i "mgr-sync refresh"
        fi
        if [ $? -eq 0 ]; then
            break
        fi
    fi
    [ $((i % 5)) -eq 0 ] && echo "...not finished yet..."
    sleep 2
done
rm -f /tmp/sync-refresh-query.sql
echo "Done."
