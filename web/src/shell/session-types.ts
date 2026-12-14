import type { components } from "../api/schema";

export type User = components["schemas"]["CurrentUserOutput"];
export type SessionUser = User & { must_change_password?: boolean };
