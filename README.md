# AI Clipping Agent

A local-first Windows application built as a modular Python project.

## Initial architecture

- pp/ - desktop interface and application controllers
- gents/ - six specialised agent modules
- core/ - shared orchestration, tasks, and communication contracts
- integrations/ - authorised connections to external platforms
- config/ - non-secret application settings
- data/ - database, logs, and reports
- workspace/ - imported videos, projects, exports, and temporary files
- sample_data/ - simulated campaigns and authorised test videos
- 	ests/ - automated tests
- docs/ - project and technical documentation
- scripts/ - development and maintenance scripts

## Development approach

Start with one Python application (a modular monolith), not six separate services.
Build and test the video-to-clips workflow before expanding the other agents.
Do not store passwords, API keys, or access tokens in source files.
