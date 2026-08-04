from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from devpilot.agents.debugger_agent import DebuggerAgent
from devpilot.agents.repository_agent import RepositoryAgent
from devpilot.api.dependencies import (
    get_app_settings,
    get_learning_engine,
    get_repository_service,
    get_security_policy,
)
from devpilot.config.settings import Settings
from devpilot.schemas.repository_api import (
    AnalyzeRepositoryRequest,
    DebuggerRequest,
    DebuggerResponse,
    DependencyAnalysisResponse,
    LearningFeedbackApiRequest,
    LearningFeedbackApiResponse,
    LearningSuggestionsApiRequest,
    LearningSuggestionsApiResponse,
    RepositoryAnalysisResponse,
    RepositoryArchitectureResponse,
    RepositoryFlowResponse,
    RepositoryIndexRequest,
    RepositoryIndexResponse,
    RepositoryPathRequest,
    RepositoryQuestionRequest,
    RepositoryQuestionResponse,
    RepositorySearchApiRequest,
    RepositorySearchApiResponse,
    RetrievalBenchmarkRequest,
    RetrievalBenchmarkResponse,
    SetupRunProgress,
    SetupRunStartResponse,
    SetupRunSummary,
    StartSetupRequest,
)
from devpilot.schemas.repository_intelligence import (
    RepositoryQuestionInput,
    RepositorySearchRequest,
)
from devpilot.schemas.setup_workflow import SetupWorkflowRequest
from devpilot.security.policy import LocalSecurityPolicy
from devpilot.security.secrets import SecretScanner
from devpilot.services.learning_engine import LearningEngine
from devpilot.services.repository_intelligence_service import RepositoryIntelligenceService
from devpilot.services.repository_service import RepositoryService
from devpilot.tools.file_system_tool import FileSystemTool
from devpilot.workflows.setup_workflow import SetupWorkflow

router = APIRouter(prefix="/repositories", tags=["repositories"])

SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RepositoryServiceDep = Annotated[RepositoryService, Depends(get_repository_service)]
SecurityPolicyDep = Annotated[LocalSecurityPolicy, Depends(get_security_policy)]
LearningEngineDep = Annotated[LearningEngine, Depends(get_learning_engine)]


def _resolve_workspace_root(settings: Settings) -> Path:
    root = Path(settings.runtime_workspace_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve_repository_path(repository_path: Path, settings: Settings) -> Path:
    path = repository_path.resolve()
    workspace_root = _resolve_workspace_root(settings)
    if not path.exists() or not path.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository path does not exist.",
        )

    try:
        path.relative_to(workspace_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Repository path must be inside the configured workspace root.",
        ) from exc

    return path


def _require_llm(settings: Settings) -> None:
    if not settings.llm_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM API key is not configured. Run `devpilot auth login`.",
        )


@router.post("/setup", response_model=SetupRunSummary)
def start_setup(
    payload: StartSetupRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
    security_policy: SecurityPolicyDep,
) -> SetupRunSummary:
    workspace_root = _resolve_workspace_root(settings)
    request = SetupWorkflowRequest(
        repository_url=payload.repository_url,
        workspace_root=workspace_root,
        branch=payload.branch,
        require_human_approval=payload.require_human_approval,
    )
    result = SetupWorkflow(security_policy=security_policy).run(request)
    return repository_service.record_setup_result(
        run_id=str(uuid4()),
        request=request,
        result=result,
    )


@router.post(
    "/setup/start",
    response_model=SetupRunStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_setup_progress(
    payload: StartSetupRequest,
    request: Request,
    settings: SettingsDep,
) -> SetupRunStartResponse:
    workspace_root = _resolve_workspace_root(settings)
    setup_request = SetupWorkflowRequest(
        repository_url=payload.repository_url,
        workspace_root=workspace_root,
        branch=payload.branch,
        require_human_approval=payload.require_human_approval,
    )
    run_id = request.app.state.setup_run_manager.start(setup_request)
    return SetupRunStartResponse(
        run_id=run_id,
        status="running",
        message="Setup run started. Poll the run progress endpoint for live phase updates.",
    )


@router.get("/setup/{run_id}", response_model=SetupRunProgress)
def get_setup_progress(run_id: str, request: Request) -> SetupRunProgress:
    progress = request.app.state.setup_run_manager.get_progress(run_id)
    if progress is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Setup run was not found in this local process.",
        )
    return progress


@router.post("/analyze", response_model=RepositoryAnalysisResponse)
def analyze_repository(
    payload: AnalyzeRepositoryRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
    security_policy: SecurityPolicyDep,
    learning_engine: LearningEngineDep,
) -> RepositoryAnalysisResponse:
    path = _resolve_repository_path(payload.repository_path, settings)
    project_info = RepositoryAgent(
        file_system_tool=FileSystemTool(workspace_root=path, security_policy=security_policy)
    ).analyze()
    dependency_analysis = RepositoryIntelligenceService().analyze_dependencies(path)
    suggestions = learning_engine.suggest_for_project(
        repository_path=path,
        project_info=project_info,
        dependency_analysis=dependency_analysis,
    )
    repository_service.record_repository_analysis(repository_path=path, project_info=project_info)
    learning_engine.record_repository_analysis(
        repository_path=path,
        project_info=project_info,
        dependency_analysis=dependency_analysis,
    )
    return RepositoryAnalysisResponse(
        project_info=project_info,
        learning_suggestions=suggestions,
    )


@router.get("/history", response_model=list[SetupRunSummary])
def list_history(
    repository_service: RepositoryServiceDep,
) -> list[SetupRunSummary]:
    return repository_service.list_setup_history()


@router.post("/index", response_model=RepositoryIndexResponse)
def index_repository(
    payload: RepositoryIndexRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
) -> RepositoryIndexResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    scan = SecretScanner().scan_repository(path)
    if scan.has_findings and not payload.allow_secret_indexing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Secret scan found {len(scan.findings)} potential secret(s). "
                "Confirm before indexing repository contents."
            ),
        )
    result = RepositoryIntelligenceService().index_repository(path, force=payload.force)
    repository_service.record_embedding_metadata(index_result=result)
    return RepositoryIndexResponse(index=result)


@router.post("/questions", response_model=RepositoryQuestionResponse)
async def ask_repository_question(
    payload: RepositoryQuestionRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
) -> RepositoryQuestionResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    answer = await RepositoryIntelligenceService().answer_question(
        RepositoryQuestionInput(
            repository_path=path,
            question=payload.question,
            top_k=payload.top_k,
            language=payload.language,
            paths=payload.paths,
        )
    )
    repository_service.record_repository_answer(
        repository_path=path,
        question=payload.question,
        answer=answer,
    )
    return RepositoryQuestionResponse(answer=answer)


@router.post("/chat", response_model=RepositoryQuestionResponse)
async def repository_chat(
    payload: RepositoryQuestionRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
) -> RepositoryQuestionResponse:
    return await ask_repository_question(payload, settings, repository_service)


@router.post("/search", response_model=RepositorySearchApiResponse)
def search_repository(
    payload: RepositorySearchApiRequest,
    settings: SettingsDep,
) -> RepositorySearchApiResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    result = RepositoryIntelligenceService().hybrid_search(
        RepositorySearchRequest(
            repository_path=path,
            query=payload.query,
            top_k=payload.top_k,
            filters=payload.filters,
        )
    )
    return RepositorySearchApiResponse(result=result)


@router.post("/code-search", response_model=RepositorySearchApiResponse)
def code_search_repository(
    payload: RepositorySearchApiRequest,
    settings: SettingsDep,
) -> RepositorySearchApiResponse:
    path = _resolve_repository_path(payload.repository_path, settings)
    result = RepositoryIntelligenceService().code_search(
        RepositorySearchRequest(
            repository_path=path,
            query=payload.query,
            top_k=payload.top_k,
            filters=payload.filters,
        )
    )
    return RepositorySearchApiResponse(result=result)


@router.post("/architecture", response_model=RepositoryArchitectureResponse)
def explain_architecture(
    payload: RepositoryPathRequest,
    settings: SettingsDep,
) -> RepositoryArchitectureResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    architecture = RepositoryIntelligenceService().explain_architecture(path)
    return RepositoryArchitectureResponse(architecture=architecture)


@router.post("/flows/authentication", response_model=RepositoryFlowResponse)
def explain_authentication_flow(
    payload: RepositoryPathRequest,
    settings: SettingsDep,
) -> RepositoryFlowResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    flow = RepositoryIntelligenceService().explain_authentication_flow(path)
    return RepositoryFlowResponse(flow=flow)


@router.post("/flows/api", response_model=RepositoryFlowResponse)
def explain_api_flow(
    payload: RepositoryPathRequest,
    settings: SettingsDep,
) -> RepositoryFlowResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    flow = RepositoryIntelligenceService().explain_api_flow(path)
    return RepositoryFlowResponse(flow=flow)


@router.post("/dependencies", response_model=DependencyAnalysisResponse)
def analyze_dependencies(
    payload: RepositoryPathRequest,
    settings: SettingsDep,
) -> DependencyAnalysisResponse:
    path = _resolve_repository_path(payload.repository_path, settings)
    analysis = RepositoryIntelligenceService().analyze_dependencies(path)
    return DependencyAnalysisResponse(analysis=analysis)


@router.post("/learning/suggestions", response_model=LearningSuggestionsApiResponse)
def suggest_learned_setup(
    payload: LearningSuggestionsApiRequest,
    settings: SettingsDep,
    security_policy: SecurityPolicyDep,
    learning_engine: LearningEngineDep,
) -> LearningSuggestionsApiResponse:
    path = _resolve_repository_path(payload.repository_path, settings)
    project_info = RepositoryAgent(
        file_system_tool=FileSystemTool(workspace_root=path, security_policy=security_policy)
    ).analyze()
    dependency_analysis = RepositoryIntelligenceService().analyze_dependencies(path)
    suggestions = learning_engine.suggest_for_project(
        repository_path=path,
        project_info=project_info,
        dependency_analysis=dependency_analysis,
        top_k=payload.top_k,
    )
    return LearningSuggestionsApiResponse(repository_path=path, suggestions=suggestions)


@router.post("/learning/feedback", response_model=LearningFeedbackApiResponse)
def record_learning_feedback(
    payload: LearningFeedbackApiRequest,
    settings: SettingsDep,
    learning_engine: LearningEngineDep,
) -> LearningFeedbackApiResponse:
    if payload.repository_path is not None:
        _resolve_repository_path(payload.repository_path, settings)
    feedback = learning_engine.record_feedback(payload)
    return LearningFeedbackApiResponse.model_validate(feedback.model_dump())


@router.post("/retrieval/benchmark", response_model=RetrievalBenchmarkResponse)
def benchmark_retrieval(
    payload: RetrievalBenchmarkRequest,
    settings: SettingsDep,
) -> RetrievalBenchmarkResponse:
    _require_llm(settings)
    path = _resolve_repository_path(payload.repository_path, settings)
    benchmark = RepositoryIntelligenceService().benchmark_retrieval(
        path,
        payload.cases,
        top_k=payload.top_k,
    )
    return RetrievalBenchmarkResponse(benchmark=benchmark)


@router.post("/debug", response_model=DebuggerResponse)
async def debug_repository(
    payload: DebuggerRequest,
    settings: SettingsDep,
    repository_service: RepositoryServiceDep,
) -> DebuggerResponse:
    _require_llm(settings)
    diagnosis = await DebuggerAgent().diagnose(payload)
    repository_service.record_debugger_interaction(payload=payload, diagnosis=diagnosis)
    return DebuggerResponse(diagnosis=diagnosis)
