"use client";
import { useEffect, useState } from "react";
import { API } from "@/lib/api/client";

type DemoAccount = {
  customer_id: string;
  email: string;
  verification_token: string;
  tier: string;
  contract_status: string;
};

export function DemoAccounts() {
  const [accounts, setAccounts] = useState<DemoAccount[]>([]);
  useEffect(() => {
    void fetch(`${API}/api/v1/demo-accounts`)
      .then((response) => response.json() as Promise<{ items: DemoAccount[] }>)
      .then((data) => setAccounts(data.items))
      .catch(() => setAccounts([]));
  }, []);
  return (
    <details className="demo-accounts">
      <summary>Demo accounts</summary>
      {accounts.map((account) => (
        <div className="demo-account" key={account.customer_id}>
          <b>{account.tier}</b> · {account.contract_status}
          <br />
          {account.email} · PIN {account.verification_token}
          <button
            type="button"
            onClick={() => {
              window.dispatchEvent(
                new CustomEvent("acme:demo-account", {
                  detail: { email: account.email, pin: account.verification_token },
                }),
              );
            }}
          >
            Use account
          </button>
        </div>
      ))}
    </details>
  );
}
