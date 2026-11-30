import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import type { SupportEvent } from "../lib/events/types";

describe("event contract", () => {
  const fixtures = JSON.parse(
    readFileSync(resolve(process.cwd(), "../shared/events/fixtures/all-events.json"), "utf8"),
  ) as Record<string, SupportEvent>;
  const schema = JSON.parse(readFileSync(resolve(process.cwd(), "../shared/events/schema.json"), "utf8")) as object;
  it("contains a fixture for every discriminated event", () => {
    const ajv = new Ajv2020({ strict: true });
    addFormats(ajv);
    const validate = ajv.compile(schema);
    expect(Object.keys(fixtures)).toHaveLength(26);
    for (const [type, event] of Object.entries(fixtures)) {
      expect(event.schema_version).toBe("1.0");
      expect(event.type).toBe(type);
      expect(event.sequence).toBeGreaterThan(0);
      expect(validate(event), JSON.stringify(validate.errors)).toBe(true);
    }
  });
});
