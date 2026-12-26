export interface ManifestFile {
	path: string;
	rows: number;
	bytes: number;
	analyte_folder?: string;
	sorted_by?: string[];
}
export interface ManifestColumn {
	name: string;
	type: string;
}
export interface Manifest {
	schema_version: string;
	compression?: string;
	row_count: number;
	/** the last commit that changed the data, and its date (schema 1.3); null fields are not known */
	data_version?: DataVersion | null;
	slim_columns: ManifestColumn[];
	detail_columns: ManifestColumn[];
	files: {
		slim_all: ManifestFile;
		slim: Record<string, ManifestFile>;
		detail: Record<string, ManifestFile>;
		/** one row per distinct source (schema 1.3) */
		sources?: ManifestFile | null;
	};
}
export interface DataVersion {
	commit: string | null;
	date: string | null;
	rows: number;
	uncommitted?: boolean;
}
export interface Analyte {
	analyte_id: string;
	analyte_folder: string;
	component: string;
	system: string;
	kind_of_property: string;
	unit: string;
	aps_percent: number;
	/** 'absolute' when the analyte's default APS is an absolute value (aps_absolute, aps_absolute_unit) */
	aps_kind?: string;
	aps_absolute?: number | string | null;
	aps_absolute_unit?: string | null;
	/** the unit absolute changes are brought to, and so the unit of an absolute APS */
	abs_unit?: string | null;
	aps_type: string;
	aps_note: string;
	synonyms: string;
	/** what the forms of the analyte are called, where its rows name several (troponin I and T) */
	variant_label?: string;
	interferent_count: number;
	evidence_tables: number;
	evidence_rows: number;
}
export interface Interferent {
	interferent_id: string;
	analyte_folder: string;
	interferent_key: string;
	interferent_canonical: string;
	concept: string;
	evidence_rows: number;
	wording_variants: number;
}
export interface Stats {
	generated_rows: number;
	by_analyte: Record<string, number>;
	plottable_by_analyte: Record<string, number>;
	by_direction: Record<string, number>;
	by_verdict: Record<string, number>;
	by_concept: Record<string, number>;
	/** Present from build 0.4.0 on; the KPI that needs them is hidden when they are absent. */
	references?: number;
	by_reference_status?: Record<string, number>;
	/** rows that carry a derived note (schema 1.3) */
	possible_repeats?: number;
	sign_conflicts?: number;
	change_in_words?: number;
	corrected_identifiers?: number;
	/** concepts merged into another one: old name -> the concept that holds their causes now */
	renamed_concepts?: Record<string, string>;
	measurand_variants?: Record<string, Record<string, number>>;
	pct_change_summary?: Record<string, { n: number; min: number; max: number; median: number }>;
}
export interface DictionaryEntry {
	position: number;
	column: string;
	parquet_column: string;
	type: string;
	values: string;
	definition: string;
}
/** One evidence row of a slim Parquet file (only the columns the views use). */
export interface SlimRow {
	row_id: string;
	analyte_id: string;
	interferent_id: string;
	interferent_canonical: string;
	concept: string;
	interferent_verbatim: string | null;
	platform: string | null;
	analyzer: string | null;
	sample_type: string | null;
	direction: string | null;
	pct_change: number | null;
	/** absolute change and its unit, where the row reports one (schema 1.1) */
	abs_change?: number | null;
	abs_unit?: string | null;
	/** the same change in the analyte's reporting unit, where it can be brought there (schema 1.2) */
	abs_change_std?: number | null;
	abs_unit_std?: string | null;
	plottable: boolean;
	aps_percent: number;
	aps_verdict: string | null;
	doi: string | null;
	pmid: string | null;
	reference_status: string | null;
	reference_origin?: string | null;
	realistic_concentration?: string | null;
	design_appropriate?: string | null;
	clinically_significant?: string | null;
	real_world?: string | null;
	/** schema 1.3: the stated direction contradicts the sign of pct_change */
	sign_conflict?: boolean | null;
	/** no change the build reads as a number, but the source does state something about it */
	change_in_words?: boolean | null;
	/** the form of the analyte the row names; null for an analyte without forms */
	measurand_variant?: string | null;
	/** causes under which the same numbers of the same source stand in another table, "; " between them */
	also_listed_under?: string | null;
	/** one key per source, whichever identifier the row carries */
	source_id?: string | null;
}
export interface SiteData {
	manifest: Manifest | null;
	manifestError: string | null;
	analytes: Analyte[];
	interferents: Interferent[];
	stats: Stats | null;
	dictionary: DictionaryEntry[];
}
