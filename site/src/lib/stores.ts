import { writable } from 'svelte/store';
import type { ApsSpec } from './aps';

/** The evidence row shown in the right-side drawer (with the APS active where it was opened). */
export const drawerRow = writable<{ id: string; spec?: ApsSpec } | null>(null);
