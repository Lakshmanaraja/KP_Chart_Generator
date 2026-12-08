# Annual Report Saved Coordinates

The annual report should generate for a saved client chart when its birth location is available. The current error identifies missing or invalid saved coordinates as the remaining failure.

## In scope

- Trace how the counsellor client form saves latitude and longitude and how the annual report API reads them.
- Handle new and existing client records whose place name exists but coordinates are missing or invalid.
- Preserve authenticated, user-scoped access to saved client records.
- Show a clear correction path when the report cannot safely determine coordinates.

## Open questions

- None. The user approved requiring counsellors to select a resolved place and save its coordinates for existing incomplete records.

## Current finding

- The API now reports that calculation fails while reading saved birth coordinates. `ClientFamilyManagement` requires a place name but allows saving without selecting a location suggestion; the suggestion callback is what fills latitude, longitude and timezone. The API reads the saved coordinates through the authenticated client-access path.
- A saved place name alone may be ambiguous, so silently geocoding it during report generation could use the wrong birthplace. The exact client coordinates have not been inspected.
- The old editor used `latitude || null`, which treated a valid latitude of zero as missing; the new editor uses null checks and accepts zero coordinates.

## Agreed approach

- Require a resolved place suggestion, with coordinates and timezone, before saving new or edited birth details. Give existing incomplete records a correction path that asks the counsellor to select the saved place again.
- Keep server validation and a clear error for legacy records until their location is corrected. Do not auto-geocode an unverified place name.
- Preserve a valid zero latitude or longitude instead of treating it as missing.

## Implementation

- The client form now requires finite coordinates and a valid timezone, clears coordinates when the place text changes, and includes incomplete existing records in the correction selector.
- Annual report generation checks the saved coordinates and timezone before calling the API and directs the user to correct the chart.
- The frontend production build succeeds. Existing lint errors in these files are unrelated `any`-type and hook-dependency diagnostics.
