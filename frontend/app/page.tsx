"use client";
import { Chat } from "@/components/chat/chat";
import { ObservabilityDrawer } from "@/components/observability/drawer";
import { VoiceControl } from "@/components/voice/voice-control";
import { useSupportSession } from "@/hooks/use-support-session";
import { HealthIndicator } from "@/components/health-indicator";
import { DemoAccounts } from "@/components/demo-accounts";
import { useVoiceSession } from "@/hooks/use-voice-session";
import { ChaosPanel } from "@/components/chaos-panel";
export default function Home() {
  const support = useSupportSession();
  const voice = useVoiceSession(support.credentials, support.messages, support.consumeEvent);
  return (
    <main>
      <header>
        <div className="brand">
          <div className="logo">A</div>
          <div>
            <b>ACME CLOUD</b>
            <span>SUPPORT INTELLIGENCE</span>
          </div>
        </div>
        <div className="header-actions">
          {support.facts.verified_identity && (
            <span className="verified-badge">✓ Verified · {support.facts.customer_id}</span>
          )}
          <DemoAccounts />
          <ChaosPanel credentials={support.credentials} />
          <HealthIndicator />
          <VoiceControl
            {...voice}
            onStart={() => void voice.start()}
            onStop={voice.stop}
            onSimulate={voice.simulate}
            onMute={voice.setMuted}
            onFallback={voice.setFallback}
          />
        </div>
      </header>
      <div className="shell">
        <Chat
          messages={support.messages}
          events={support.events}
          facts={support.facts}
          connection={support.connection}
          error={support.error}
          busy={support.busy}
          onSend={(text) => void support.submit(text)}
          onConfirm={(event, decision) => void support.confirm(event, decision)}
          onStop={() => void support.stop()}
          onRegenerate={() => void support.regenerate()}
          onRetry={() => void support.retry()}
        />
        <ObservabilityDrawer events={support.events} credentials={support.credentials} />
      </div>
      <footer>
        <span>ACME CLOUD · DEMO ENVIRONMENT · {support.connection}</span>
        <nav>
          <a href="#">Privacy</a>
          <a href="#">Status</a>
          <a href="#">Human support</a>
        </nav>
      </footer>
    </main>
  );
}
