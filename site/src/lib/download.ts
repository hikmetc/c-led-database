/** Offer a text as a file. Nothing leaves the browser. */
export function saveText(name: string, type: string, parts: BlobPart[]): void {
	const a = document.createElement('a');
	a.href = URL.createObjectURL(new Blob(parts, { type }));
	a.download = name;
	document.body.append(a);
	a.click();
	a.remove();
	setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
