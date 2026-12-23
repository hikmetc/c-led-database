/**
 * A concept as one segment of a web address. A concept is a name chosen by a person, so it may hold
 * a character that means something in an address: "Hematocrit / hemoglobin concentration" would be
 * two folders. Such a name is written in the plain form (lower case, words joined by "_"); every
 * other name is its own address, so no existing address changes.
 * Plain JavaScript, because svelte.config.js uses it too.
 * @param {string} concept
 * @returns {string}
 */
export function conceptPath(concept) {
	if (/^[A-Za-z0-9_-][A-Za-z0-9 _-]*$/.test(concept)) return concept;
	return (
		concept
			.normalize('NFKD')
			.toLowerCase()
			.replace(/[\u0300-\u036f]/g, '')
			.replace(/[^a-z0-9]+/g, '_')
			.replace(/^_+|_+$/g, '') || 'concept'
	);
}
