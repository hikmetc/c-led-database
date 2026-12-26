import { base } from '$app/paths';

/**
 * The permanent address of an evidence row. It is a query on one existing page, so the server
 * answers 200; a path per row could only be answered by the 404 page of a static host. The
 * older form /row/<id>/ is still understood by that page.
 */
export function rowHref(id: string): string {
	return `${base}/row/?id=${encodeURIComponent(id)}`;
}
