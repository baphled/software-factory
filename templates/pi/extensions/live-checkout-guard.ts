/**
 * live-checkout-guard: keeps edits out of the factory's live checkout, the one the `factory` command runs from (idea
 * 5 of the gstack and pstack study, from gstack's freeze hook).
 *
 * Blocks the edit and write tools when their path resolves inside the live checkout named below. Changes to those
 * projects are made in a worktree (`<project>.git/wt-<job>`) and reach the integration branch by pull request only.
 * Reading, and running the checkout's scripts, stay allowed. A deliberate owner sitting turns it off with
 * LIVE_CHECKOUT_EDIT=owner-session.
 *
 * Bash is not checked: a shell command can write anywhere. This is a tripwire for the file tools, not a sandbox.
 */

import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join, resolve, sep } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

/** The only value of LIVE_CHECKOUT_EDIT that turns the guard off. */
const OWNER_SESSION = "owner-session";

/** The `factory` command link, in the user's bin folder; its real path is `<checkout>/pipeline/<script>`. */
const COMMAND = join(homedir(), ".local/bin/factory");

/** The live checkout the command link names, two folders up from its real path. Read at each call; no link, a broken
 * one or another shape names none, and the guard then blocks nothing. */
function linkedCheckout(command: string): string | undefined {
	let script: string;
	try {
		script = realpathSync(command);
	} catch {
		return undefined;
	}
	const pipeline = dirname(script);
	return basename(pipeline) === "pipeline" ? dirname(pipeline) : undefined;
}

/** The live checkout a path falls inside, or undefined; `~` and relative paths are resolved first. */
export function liveCheckoutOf(path: string, cwd: string, command: string = COMMAND): string | undefined {
	const bare = path.replace(/^@/, "");
	const expanded = bare === "~" ? homedir() : bare.startsWith("~/") ? resolve(homedir(), bare.slice(2)) : bare;
	const target = resolve(cwd, expanded);
	const root = linkedCheckout(command);
	return root !== undefined && (target === root || target.startsWith(root + sep)) ? root : undefined;
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		if (process.env.LIVE_CHECKOUT_EDIT === OWNER_SESSION) {
			return undefined;
		}
		if (event.toolName !== "edit" && event.toolName !== "write") {
			return undefined;
		}
		const path = (event.input as { path?: unknown }).path;
		if (typeof path !== "string") {
			return undefined;
		}
		const root = liveCheckoutOf(path, ctx.cwd);
		if (root === undefined) {
			return undefined;
		}
		const reason =
			`Blocked by the live-checkout-guard rule: ${event.toolName} on "${path}" is inside the live checkout ${root}. ` +
			"Make the change in a worktree of the project (<project>.git/wt-<job>) and deliver it by pull request.";
		if (ctx.hasUI) {
			ctx.ui.notify(reason, "warning");
		}
		return { block: true, reason };
	});
}
