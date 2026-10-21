/**
 * Which state a patient-scoped view should show. Extracted as a pure
 * function because the distinction matters: "Patient not found" must
 * only appear after data has actually loaded — when the initial load
 * FAILED, the honest state is a connection failure (the patient's
 * status is unknown), and while loading it is neither.
 */
export type PatientViewState =
  | "found"
  | "connection-failed"
  | "loading"
  | "not-found";

export function patientViewState(
  hasPatient: boolean,
  loaded: boolean,
  loadError: string | null,
): PatientViewState {
  if (hasPatient) return "found";
  if (loadError) return "connection-failed";
  if (!loaded) return "loading";
  return "not-found";
}
