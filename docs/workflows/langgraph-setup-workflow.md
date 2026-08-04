# LangGraph Setup Workflow

## Why LangGraph

The repository setup flow has moved beyond a simple linear script. It now needs conditional routing, bounded retries, parallel work, human approval, and failure recovery. LangGraph is useful here because it makes those behaviors explicit graph edges instead of burying them inside procedural `if` statements.

Benefits:

- Durable state model: every node reads and writes a shared typed state.
- Explicit routing: success, retry, approval, and recovery paths are visible in graph configuration.
- Parallel execution: environment checking and setup planning can run after repository analysis in the same graph superstep.
- Retry policy: transient node exceptions can be retried at the graph node level.
- Human-in-the-loop support: approval nodes can pause execution with LangGraph interrupts.
- Future observability: node boundaries map cleanly to progress events, audit logs, traces, and UI step timelines.

## Node Map

```text
START
  -> clone_agent
  -> repository_agent
  -> environment_agent
  -> human_approval_agent
  -> install_agent
  -> runtime_agent
  -> log_capture_agent
  -> END

repository_agent
  -> planning_agent

environment_agent + planning_agent
  -> human_approval_agent

human_approval_agent
  -> install_agent | failure_recovery_agent

install_agent
  -> install_agent | runtime_agent | failure_recovery_agent

runtime_agent
  -> runtime_agent | log_capture_agent | failure_recovery_agent

failure_recovery_agent
  -> log_capture_agent
```

## Agent Responsibilities

- `CloneAgent`: clones the repository through `GitTool`.
- `RepositoryAnalysisAgent`: invokes deterministic `RepositoryAgent`.
- `EnvironmentAgent`: checks local executable availability through `EnvironmentTool`.
- `SetupPlanningAgent`: selects deterministic install and run commands from `ProjectInfo`.
- `HumanApprovalAgent`: optionally pauses before install/run actions.
- `DependencyInstallAgent`: executes dependency installation through `TerminalTool`.
- `RuntimeAgent`: starts the project through `TerminalTool`.
- `FailureRecoveryAgent`: normalizes failure reasons for final reporting.
- `LogCaptureAgent`: captures install and run command output.

## Routing Behavior

- Environment incompatibility routes to failure recovery.
- Human rejection routes to failure recovery.
- Install failure retries until `max_install_retries` is exhausted.
- Runtime failure retries until `max_run_retries` is exhausted.
- Successful runtime execution routes to log capture and completes.

