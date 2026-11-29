# Changelog
## [v1.4.0](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.4.0) - 2026-11-29
### Features:
- Added an option to automatically refresh briefing contents when callsign.ini or briefing.txt changes.
- Between the releases 1.3.1 and 1.4.0 a standalone cli was much improved by oakdesign and is now provided as a standalone binary along with the release.
- New map features:
  - Can now expand the map view;
  - Drawing toolbar adapted from BMS Cards app;
  - Show spotted units and airfields on the map;
  - For a SAM, threat steerpoint circle or arbitrary drawn threat circle show LOS at particular altitude. 
### Improvements:
- Auto-export and the new auto-refresh settings moved to the "Settings" tab, and their state can now be saved to config.ini from there.
- MFOB is now computed for later steerpoints even if the computation for the earlier ones fails for some reason; the reason for failure is explained in the tooltip.
- (back end) version display in app switched to git-based.
- Can now reset bullseye position to the one from the loaded save without re-loading said save.
### Bugfixes:
- Properly handle water elevation; don't write negative elevation into the callsign.ini (relevant for the pop-up computer, offset aimpoints and map elevation display).
- Force reload more .js on version bumb. 
- Fixes for chart data lookup.

## [v1.3.2](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.3.2) - 2026-11-21
- Fix for 4.38.2 save file loading with malformed rack data (Havhingstor).
- More robust laser code handling (Havhingstor)

## [v1.3.1](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.3.1) - 2026-10-17
Hotfix: restore drag-and-drop functionality in kneeboard ordering

## [v1.3](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.3) - 2026-10-15

### Features:
- Re-worked the layout editing interface. 
- User can now select font size and spacing type per page. This, for example, allows to approximate WDP-style kneeboards closely.
- Added an ATIS section (not really a realistic/BMS ATIS string, just some weather info, most importantly QNH that was not available before).
- Added fuel, weight and drag calculations to the admin tab.
- Added experimental liftoff speed calculation. 
- Added laser code loading from the save file (Havhingstor).
- Added MFOB (minimal fuel on board) calculation to the flight plan. 
- TCN can be set to BMS AI-pilots' default setup (Havhingstor).
### Improvements:
- Flight plan and pop-up computer now use magnetic headings.
- Back-end template handling refactoring.
- Unified the style of dialogues and tooltips across the app.
- Added a dedicated pop-up section to the briefing, that gets auto-populated with pop-up computer data.
- Steerpoints 1-25 can now be recognized as target steerpoints as well (Havhingstor)
- Various template and interface fixes.
### Bugfixes:
- Better handling of some airfield names/laxer error handling (oakdesign).
- Fixed incorrect loading of the support section in a TE (Havhingstor).
- Fallback to --no-tray when system tray library is not available on Linux.
- Fixed incorrect ILS frequency assignment (thanks therealharold for the detailed report).
- Fixed campaign directory lookup relying on the wrong variable in some cases.

## [v1.2](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.2) - 2026-09-06
- ground, parking and approach chart generation added;
- loading bars added to better communicate the app state;
- local map style improved.
 

## [v1.1](https://github.com/UOAF/bms_html_briefing/releases/tag/v1.1) - 2026-08-13
Minor fixes to workflow; if you have some custom template these should transfer no problem (except for map-related ones)

Improvements:
- an ability to not choose any supporting squadron;
- can toggle own flight path in the map view when the .cam is loaded;
- improvements to .pdf generation pipeline;
- small version checker will show a link to a newer version if it is found on github.
Fixes:
- logo should now scale correctly.

## [1.0](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/1.0) - 2026-05-31
- complete map revamp - can now load satellite imagery.
- DTC tab:
  - computer to calculate pop-up attack parameters;
  - offset aimpoint management;
  - set some ICP/FCC defaults (BINGO, ALOW, bomb and missile settings)
- manager for kneeboard export order for briefing pages and external images;
- can now view briefing page-by-page instead of continuous scroll.

## [0.9](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.9) - 2026-05-02
1. .cam save file can now be loaded:
   - to auto-place bullseye on the map;
   - provide information about another package (that can now be chosen in the briefing preview window);
   - compute moon information (rise and set times, moon phase).
2. App should now launch into tray instead of a separate console window.
3. Quit button added to the interface.
4. Custom checklist can now be edited in the app and saved permanently.
5. Minor template improvements.

## [0.8](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.8) - 2026-02-27
- added checkbox for auto-export;
- fixed a bug with wrong export when both custom output folders were set;
- images can now be pasted into text fields (thanks Toro for this suggestion);
- beautification of the web interface and kneeboard export.

## [0.7.1_hotfix](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.7.1_hotfix) - 2025-12-21
A hotfix release to improve the newline handling. Replace the 0.7 executable (see previous release) with the new one.

## [0.7](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.7) - 2025-12-13
Major overhaul, see the new README.md. App now has a graphical interface in browser, served via fatapi + uvicorn.

## [0.6](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.6) - 2025-10-27
* (WARNING: potentially breaking, update your config.ini) BMS folder and callsign are now read from Windows registry;
* kneeboard sections can now be folded and unfolded;
* font size and page width separated into a .css file.

## [0.5](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.5) - 2025-10-11
* added a map widget (uses [Leaflet](https://leafletjs.com/));
* added an ability to add target reference images;
* many minor fixes and default layout changes.

## [0.4](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.4) - 2025-09-28
* added buttons to reload/reset content
* minor template tweaks
* monitor mode now default

## [0.3](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.3) - 2025-09-27
* Added an option to monitor file changes.
* Added comm ladder.
* Added basic debug log.

## [0.2](https://codeberg.org/wsywsy/bms_html_briefing/releases/tag/0.2) - 2025-09-26
First public release.
