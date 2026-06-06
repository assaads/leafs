"""Tests for domain detection and domain pack system."""

import pytest
from scripts.lib.domains import (
    detect_domains_from_paths,
    detect_domains_from_prompt,
    map_domain_to_agent,
    infer_active_domains,
    ALL_DOMAINS,
    DOMAIN_TO_AGENT_MAP,
    DOMAIN_KEYWORDS,
    DOMAIN_PATTERNS,
)


class TestDomainDetectionFromPaths:
    """Test domain detection from file paths."""

    def test_detect_docker_from_dockerfile(self):
        """Detect docker domain from Dockerfile."""
        paths = ["Dockerfile", "docker-compose.yml"]
        result = detect_domains_from_paths(paths)
        assert "docker" in result

    def test_detect_docker_from_compose_files(self):
        """Detect docker domain from compose files."""
        paths = ["compose.yaml", "docker-compose.yaml"]
        result = detect_domains_from_paths(paths)
        assert "docker" in result

    def test_detect_terraform_from_tf_files(self):
        """Detect terraform domain from .tf files."""
        paths = ["main.tf", "variables.tf", "terraform/backend.tf"]
        result = detect_domains_from_paths(paths)
        assert "terraform" in result

    def test_detect_kubernetes_from_manifests(self):
        """Detect kubernetes domain from k8s manifests."""
        paths = ["deployment.yaml", "service.yaml", "helm/Chart.yaml"]
        result = detect_domains_from_paths(paths)
        assert "kubernetes" in result

    def test_detect_backend_from_api_dirs(self):
        """Detect backend domain from API directory structure."""
        paths = ["api/routes.py", "app/main.py", "src/api/users.py"]
        result = detect_domains_from_paths(paths)
        assert "backend" in result

    def test_detect_fastapi_from_fastapi_keywords(self):
        """Detect fastapi domain from FastAPI-specific files."""
        paths = ["app/routers.py", "app/dependencies.py"]
        result = detect_domains_from_paths(paths)
        assert "fastapi" in result

    def test_detect_testing_from_test_files(self):
        """Detect testing domain from test files."""
        paths = ["test_api.py", "tests/test_users.py", "pytest.ini"]
        result = detect_domains_from_paths(paths)
        assert "testing" in result

    def test_detect_cicd_from_workflow_files(self):
        """Detect CI/CD domain from workflow files."""
        paths = [".github/workflows/ci.yml", "Jenkinsfile", ".gitlab-ci.yml"]
        result = detect_domains_from_paths(paths)
        assert "cicd" in result

    def test_detect_frontend_from_ui_files(self):
        """Detect frontend domain from UI files."""
        paths = ["src/components/Button.tsx", "app/page.tsx", "styles.css"]
        result = detect_domains_from_paths(paths)
        assert "frontend" in result

    def test_detect_database_from_db_files(self):
        """Detect database domain from database files."""
        paths = ["migrations/001_init.sql", "prisma/schema.prisma", "models.py"]
        result = detect_domains_from_paths(paths)
        assert "database" in result

    def test_detect_auth_from_auth_files(self):
        """Detect auth domain from auth-related files."""
        paths = ["auth/middleware.py", "lib/auth.ts", "security/jwt.py"]
        result = detect_domains_from_paths(paths)
        assert "auth" in result

    def test_return_general_for_unknown_paths(self):
        """Return general domain when no specific domain detected."""
        paths = ["README.md", "LICENSE", "docs/architecture.md"]
        result = detect_domains_from_paths(paths)
        assert "general" in result

    def test_detect_multiple_domains(self):
        """Detect multiple domains from mixed paths."""
        paths = ["Dockerfile", "main.tf", "api/routes.py"]
        result = detect_domains_from_paths(paths)
        assert "docker" in result
        assert "terraform" in result
        assert "backend" in result

    def test_empty_paths_returns_general(self):
        """Return general domain for empty path list."""
        result = detect_domains_from_paths([])
        assert "general" in result


class TestDomainDetectionFromPrompt:
    """Test domain detection from prompt text."""

    def test_detect_docker_from_prompt(self):
        """Detect docker domain from Docker keywords in prompt."""
        prompt = "Build a Docker image with multi-stage build"
        result = detect_domains_from_prompt(prompt)
        assert "docker" in result

    def test_detect_terraform_from_prompt(self):
        """Detect terraform domain from Terraform keywords."""
        prompt = "Create a Terraform module for S3 bucket"
        result = detect_domains_from_prompt(prompt)
        assert "terraform" in result

    def test_detect_kubernetes_from_prompt(self):
        """Detect kubernetes domain from K8s keywords."""
        prompt = "Deploy ingress with TLS certificate"
        result = detect_domains_from_prompt(prompt)
        assert "kubernetes" in result

    def test_detect_backend_from_prompt(self):
        """Detect backend domain from API keywords."""
        prompt = "Add authentication endpoint to the API"
        result = detect_domains_from_prompt(prompt)
        assert "backend" in result

    def test_detect_testing_from_prompt(self):
        """Detect testing domain from test keywords."""
        prompt = "Write unit tests with pytest mocks"
        result = detect_domains_from_prompt(prompt)
        assert "testing" in result

    def test_detect_cicd_from_prompt(self):
        """Detect CI/CD domain from pipeline keywords."""
        prompt = "Configure GitHub Actions workflow with caching"
        result = detect_domains_from_prompt(prompt)
        assert "cicd" in result

    def test_empty_prompt_returns_empty_list(self):
        """Return empty list for empty prompt."""
        result = detect_domains_from_prompt("")
        assert result == []

    def test_unknown_keywords_returns_empty_list(self):
        """Return empty list for unrelated keywords."""
        result = detect_domains_from_prompt("How is the weather today?")
        assert result == []


class TestDomainToAgentMapping:
    """Test domain to agent memory target mapping."""

    def test_map_docker_to_docker_specialist(self):
        """Map docker domain to docker-specialist agent."""
        result = map_domain_to_agent("docker")
        assert "docker-specialist" in result

    def test_map_terraform_to_infra_specialist(self):
        """Map terraform domain to infra-specialist agent."""
        result = map_domain_to_agent("terraform")
        assert "infra-specialist" in result

    def test_map_kubernetes_to_infra_specialist(self):
        """Map kubernetes domain to infra-specialist agent."""
        result = map_domain_to_agent("kubernetes")
        assert "infra-specialist" in result

    def test_map_backend_to_backend_specialist(self):
        """Map backend domain to backend-specialist agent."""
        result = map_domain_to_agent("backend")
        assert "backend-specialist" in result

    def test_map_fastapi_to_backend_specialist(self):
        """Map fastapi domain to backend-specialist agent."""
        result = map_domain_to_agent("fastapi")
        assert "backend-specialist" in result

    def test_map_testing_to_backend_specialist(self):
        """Map testing domain to backend-specialist agent."""
        result = map_domain_to_agent("testing")
        assert "backend-specialist" in result

    def test_map_database_to_backend_specialist(self):
        """Map database domain to backend-specialist agent."""
        result = map_domain_to_agent("database")
        assert "backend-specialist" in result

    def test_map_auth_to_backend_specialist(self):
        """Map auth domain to backend-specialist agent."""
        result = map_domain_to_agent("auth")
        assert "backend-specialist" in result

    def test_map_cicd_to_infra_specialist(self):
        """Map CI/CD domain to infra-specialist agent."""
        result = map_domain_to_agent("cicd")
        assert "infra-specialist" in result

    def test_map_frontend_to_frontend_specialist(self):
        """Map frontend domain to frontend-specialist agent."""
        result = map_domain_to_agent("frontend")
        assert "frontend-specialist" in result

    def test_map_general_returns_empty_list(self):
        """General domain maps to no specific agent."""
        result = map_domain_to_agent("general")
        assert result == []

    def test_map_unknown_domain_returns_empty_list(self):
        """Unknown domain returns empty list."""
        result = map_domain_to_agent("unknown")
        assert result == []


class TestActiveDomainInference:
    """Test inference of active domains from combined context."""

    def test_infer_from_paths_only(self):
        """Infer active domains from file paths only."""
        result = infer_active_domains(paths=["Dockerfile", "api/routes.py"])
        assert "docker" in result
        assert "backend" in result

    def test_infer_from_prompt_only(self):
        """Infer active domains from prompt only."""
        result = infer_active_domains(prompt="Create a Kubernetes deployment")
        assert "kubernetes" in result

    def test_combine_paths_and_prompt(self):
        """Combine domains from both paths and prompt."""
        result = infer_active_domains(
            paths=["Dockerfile"],
            prompt="and configure Terraform backend"
        )
        assert "docker" in result
        assert "terraform" in result

    def test_deduplicate_domains(self):
        """Return unique domains only."""
        result = infer_active_domains(
            paths=["Dockerfile"],
            prompt="Build Docker image"
        )
        assert result.count("docker") == 1

    def test_empty_context_returns_general(self):
        """Return general domain when no context provided."""
        result = infer_active_domains()
        assert "general" in result

    def test_all_domains_defined(self):
        """Verify all expected domains are defined."""
        expected = {"docker", "terraform", "kubernetes", "backend", "fastapi",
                    "testing", "cicd", "frontend", "database", "auth", "general"}
        assert set(ALL_DOMAINS) == expected

    def test_domain_to_agent_map_complete(self):
        """Verify all non-general domains have agent mappings."""
        for domain in ALL_DOMAINS:
            if domain != "general":
                agents = map_domain_to_agent(domain)
                assert agents, f"Domain {domain} has no agent mapping"
