/**
 * factory-home-guard: keeps agents out of a project's `.factory` home.
 *
 * Blocks ANY tool call (read, grep, find, ls, bash, edit, write, ...) whose
 * input, serialised to text, names a sensitive path under `.factory`:
 *   .factory/keys, .factory/config.json, .factory/app-credentials.json,
 *   .factory/state, and any *.pem or *.key under a .factory folder.
 * The block reason names the rule and tells the agent to stop and ask the owner.
 *
 * A coordinator may still move those files with ordinary shell commands in a
 * deliberate sitting: start that session with FACTORY_HOME_ACCESS=owner-session.
 *
 * This is a tripwire on the text of a tool call, not a sandbox: a command that
 * hides the path (cd, variables, symlinks) is not caught.
 */

import { homedir } from "node:os";
import { resolve } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

/** The only value of FACTORY_HOME_ACCESS that turns the guard off. */
const OWNER_SESSION = "owner-session";

/** Literal path fragments, matched against the serialised tool input. Exported for the test beside this file. */
export const NAMED_PATHS = [
	".factory/keys",
	".factory/config.json",
	".factory/app-credentials.json",
	".factory/state",
	// The software factory publisher service home (keys, per-project config, state): job 2026-12-10-publisher-step3.
	resolve(homedir(), ".local/share/software-factory/publisher"),
	"~/.local/share/software-factory/publisher",
];

/** Any *.pem or *.key at any depth under a .factory folder. */
const KEY_FILE_UNDER_FACTORY = /\.factory\/[^"\s]*\.(pem|key)\b/i;

/** The part of the tool input that names a sensitive path, or undefined. */
function sensitivePath(input: unknown): string | undefined {
	const text = JSON.stringify(input ?? "");
	for (const path of NAMED_PATHS) {
		if (text.includes(path)) {
			return path;
		}
	}
	return text.match(KEY_FILE_UNDER_FACTORY)?.[0];
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		if (process.env.FACTORY_HOME_ACCESS === OWNER_SESSION) {
			return undefined;
		}

		const hit = sensitivePath(event.input);
		if (hit === undefined) {
			return undefined;
		}

		const reason =
			`Blocked by the factory-home-guard rule: this ${event.toolName} call names "${hit}", ` +
			"which is part of a project's .factory home (signing keys, config, credentials, state). " +
			"Agents do not read those. Stop and ask the owner.";
		if (ctx.hasUI) {
			ctx.ui.notify(reason, "warning");
		}
		return { block: true, reason };
	});
}
