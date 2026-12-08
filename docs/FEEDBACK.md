# Feedback, shadow mode and the daily review

How to tell the investigator when it was right or wrong, what it learns from that (and what it never touches),
and how to roll it out without putting unchecked answers in front of on-call.

## Feedback on each answer

Every finished report in the console ends with **Was this right?**: *Correct*, *Partly* or *Wrong*. *Partly* and
*Wrong* open a short form for the actual cause (service, category, a note). The same thing over HTTP:

```bash
curl -X POST http://127.0.0.1:8765/api/runs/<run_id>/feedback \
  -H 'Content-Type: application/json' \
  -d '{"verdict": "wrong", "by": "sam",
       "actual_cause": {"service": "payments-db", "category": "resource_exhaustion", "note": "disk filled"}}'

curl http://127.0.0.1:8765/api/runs/<run_id>/feedback      # the saved feedback, and whether this run takes any
```

`verdict` is `correct`, `partly` or `wrong`. `actual_cause` is optional and only goes with `partly` or `wrong`;
`category` is one of the fault categories the reports use (the GET response lists them). Sending feedback again
replaces the earlier answer. With console auth on, these endpoints need the same credentials as the rest of the API.

Feedback is saved next to the run, in `runs/<run_id>/feedback.json`. Runs that are still going return `409`. The
recorded runs that ship with the project are read-only and return `403`, and the console hides the row for them.

## What it learns, and what it never touches

| Feedback | Stored with the run | Written to your knowledge base (`KB_DIR`) |
|---|---|---|
| *Correct*, on a run that named a cause | yes | that cause, tagged "confirmed by a human" |
| *Partly* or *Wrong*, with the actual cause | yes | the actual cause, tagged "corrected by a human"; the run's own entry is marked wrong |
| *Partly* or *Wrong*, no cause given | yes | nothing new; earlier entries from this run are marked wrong |
| *Correct*, on a run that named no cause | yes | nothing |
| any, with `KB_DIR` unset | yes | nothing (the response says so) |

Later runs read these entries through the past-incidents tool, with the tag, and still treat them as a hint, never
as proof. Each entry is its own document (`feedback:<run_id>`), so a later run on the same incident cannot overwrite
what a person said.

Never written, whatever the settings:

- anything under `data/`: ground truth, scenario worlds, ITBench worlds, recorded demo runs. A `KB_DIR` that points
  there is refused: investigations will not start with it, and feedback is saved with the run only, with the
  response saying why nothing was learned;
- a run's scenario-seeded knowledge base (`runs/<run_id>/kb`), which is read-only anyway;
- the evaluation set. Evaluation never reads `KB_DIR`: every evaluation run gets its own read-only copy seeded
  from its scenario, so feedback cannot change a score. A test checks this.

Note: with `KB_DIR` set, every run also writes its own result and lessons back to the knowledge base (status
"confirmed" when the critic approved it, "unresolved" otherwise). That existing write-back does not wait for a
human. Feedback adds the human layer on top: confirmations, corrections, and marking a run's entry as wrong.

### Turning corrections into evaluation cases

```bash
investigator feedback export --out review/
```

writes one folder per run marked *Partly* or *Wrong* with an actual cause: `ground_truth.json` in the evaluation
schema (cause filled, evidence fields left for you), `incident.json`, and `source.json` (the run, the feedback, and
what the run said). These are candidates only. Nothing is added to the evaluation set: a person reviews each one,
builds its scenario world, and copies it in by hand. The command refuses an `--out` under `data/`.

## Shadow mode

While you build trust, post reports to a private review channel instead of on-call:

```bash
REPORT_MODE=shadow                 # on_call (default) | shadow
SLACK_SHADOW_CHANNEL_ID=C0123456   # the review channel; the bot must be a member
SLACK_BOT_TOKEN=xoxb-...
```

Shadow mode fails closed: if `SLACK_SHADOW_CHANNEL_ID` is missing, reports stay on the local synthetic Slack (saved
in `runs/<run_id>/slack.json`) and nothing is sent to `SLACK_CHANNEL_ID`. Each run records its mode in `meta.json`,
and the console shows "Posted to the review channel" for shadow runs.

## Daily review

```bash
investigator review --since 24h          # markdown on stdout
investigator review --since 24h --post   # and post it to Slack
```

It reads the run logs in `RUNS_DIR` started within the window and reports: runs by verdict, finished and unfinished;
human feedback counts; runs marked wrong or partly right, with the actual cause; inconclusive runs; data sources
that kept failing (two or more errors or circuit-breaker trips) or kept returning nothing (at least 3 empty answers
making up 60% or more of their calls; some empty answers are normal); and cost (data queries, model calls, tokens,
investigation time). `--since` takes minutes, hours, days or weeks: `90m`, `24h`, `7d`, `2w`.

`--post` sends it to `SLACK_SHADOW_CHANNEL_ID` when set, otherwise `SLACK_CHANNEL_ID`. Without a bot token it prints
"Not posted" and why.

Scheduling is yours. Examples, each running at 09:00 every day:

**cron**

```cron
0 9 * * *  cd /srv/incident-investigator && uv run investigator review --since 24h --post >> runs/review.log 2>&1
```

**Docker Compose** (one-off, from your scheduler, against the same `runs` volume and `.env`)

```bash
docker compose run --rm investigator investigator review --since 24h --post
```

**Kubernetes CronJob**

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: investigator-review
spec:
  schedule: "0 9 * * *"
  concurrencyPolicy: Forbid
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: OnFailure
          containers:
            - name: review
              image: incident-investigator:local      # the same image as the console
              args: ["investigator", "review", "--since", "24h", "--post"]
              envFrom:
                - secretRef:
                    name: investigator-env            # SLACK_BOT_TOKEN, SLACK_SHADOW_CHANNEL_ID, ...
              volumeMounts:
                - name: runs
                  mountPath: /app/runs
                  readOnly: true
          volumes:
            - name: runs
              persistentVolumeClaim:
                claimName: investigator-runs          # the console's runs volume
```

## Rolling it out

`REPORT_MODE` applies to the whole deployment, so scope the rollout by what you send it.

1. **Start small, in shadow.** Send it the incidents of one service you know well (for example, only that service's
   alerts), with `REPORT_MODE=shadow` and a review channel that the service's owners are in.
2. **Mark every answer.** One click per report. Give the actual cause when it was wrong; that is what later runs
   learn from, and what `feedback export` turns into new test cases.
3. **Read the daily review.** Watch the wrong and partly-right list, the inconclusive runs (often a missing or broken
   data source, which the sources section names) and the cost.
4. **Widen when the record supports it.** When the review shows a steady run of correct answers and the wrong ones are
   understood, add the next service, still in shadow. Switch to `REPORT_MODE=on_call` only once the services it
   covers have that record.
5. **Keep reviewing.** Leave the daily review running after go-live, and keep exporting corrections into reviewed
   evaluation cases, so the test set follows the incidents you actually have.
