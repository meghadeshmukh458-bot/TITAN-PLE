# TITAN-PLE architecture

```mermaid
flowchart TD
  A[PLE task instruction + project folder] --> B[Task inventory and planning]
  B --> C[Document / drawing / spreadsheet extraction]
  C --> D[Discipline routing]
  D --> E1[Structural analysis]
  D --> E2[Civil analysis]
  D --> E3[Electrical analysis]
  D --> E4[Mechanical analysis]
  E1 --> F[Tool execution: shell, Python, CAD, MCP]
  E2 --> F
  E3 --> F
  E4 --> F
  F --> G[Evidence ledger + calculations]
  G --> H[Independent verification loop]
  H -->|Issues found| C
  H -->|Checks complete / limitations logged| I[Deliverable generation]
  I --> J[Final file inspection + grader summary]
```

The four discipline labels are routing hints, not isolated expert models. The same model and evidence rules are used throughout.
