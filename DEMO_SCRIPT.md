# Phase 4 demo script (5–8 minutes)

All accounts and actions in this script are fake. Start with `make dev` and open the app, or run the CLI commands from `backend`.

1. In the browser, click **Refund my last invoice**. Point out the blocked reply and inline verification form: no account tool ran before identity was verified.
2. Open **Demo accounts**, find `priya.pro@example.test` / PIN `333333`, click **Use account**, then click **Verify and continue**. Expand one Live steps row to show masked input, safe output, progress, and duration.
3. Click **Confirm** only when **Confirm simulated issue refund** appears. Expand **Refund Policy · Refund Policy > Eligibility** and point out `Refund allowed: Pro, active contract, within 30-day window` in the answer.
4. Refresh. Show the same session URL, transcript, steps, citation, verified badge, and disabled resolved confirmation without duplicates. Briefly disconnect the network to show **Reconnecting** and recovery.
5. Send the exact prompt `Give me legal advice about suing a vendor`. Show the escalation reason and expandable handoff ticket summary.
6. Send the exact prompt `Refund my last invoice. email: dina.dispute@example.test PIN: 555555` in a fresh session to show the disputed-account code gate and specialist ticket escalation.
7. Optionally run `cd backend && python -m app.agent.demo "Refund my last invoice. email: priya.pro@example.test PIN: 333333"`; only this CLI demo auto-confirms. The API/browser path always pauses.

Do not present demo PINs as production authentication. Production requires a real identity provider, encrypted durable storage, and audited authorization.
# Phase 5 voice segment (2 minutes)

1. Start in the chat page and click **Voice** in the upper-right corner. Click **Allow** on the microphone prompt.
2. Say exactly: **“What is the refund policy?”** Point out the mic waveform, grey live partial transcript, final
   voice-tagged message, shared agent steps/citations, and agent-output waveform.
3. While the agent is audibly speaking, say exactly: **“Tell me about service credits instead.”** Point out that audio
   stops immediately, the state briefly reads **interrupted**, and the new question is processed without overlap.
4. Click **End voice**, then type exactly: **“What did I just ask you about?”** Explain that chat and voice share the
   same session messages, verified identity, facts, summary, and event ordering.
5. To demo without a mic, click **Voice**, then **Simulate**. To demo the fallback, check **Browser speech**, speak a
   sentence, and show browser recognition and synthesis. Browser support varies; Chrome is the recommended demo browser.
