"""Domain detection and domain pack system for LeaFS v2.

This module provides:
- Domain detection from file paths
- Domain detection from prompt text
- Domain-to-agent memory mapping
- Active domain inference from combined context
"""

from typing import List, Optional


# All supported domains
ALL_DOMAINS = [
    "docker",
    "terraform",
    "kubernetes",
    "backend",
    "fastapi",
    "testing",
    "cicd",
    "frontend",
    "database",
    "auth",
    "general",
]


# Domain-specific file path patterns
DOMAIN_PATTERNS = {
    "docker": [
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yaml",
        "compose.yml",
        ".dockerignore",
        "docker/",
    ],
    "terraform": [
        ".tf",
        "terraform.tf",
        "terraform.tfstate",
        "terraform/",
        "main.tf",
        "variables.tf",
        "outputs.tf",
    ],
    "kubernetes": [
        ".yaml",
        "k8s/",
        "kubernetes/",
        "helm/",
        "Chart.yaml",
        "values.yaml",
        "deployment.yaml",
        "service.yaml",
        "ingress.yaml",
    ],
    "backend": [
        "api/",
        "src/api/",
        "app/",
        "src/controllers/",
        "routes.py",
        "main.py",
        "server/",
    ],
    "fastapi": [
        "routers.py",
        "dependencies.py",
        "middleware.py",
        "app/",
    ],
    "testing": [
        "test_",
        "_test.py",
        "tests/",
        "pytest.ini",
        "conftest.py",
        ".pytest",
    ],
    "cicd": [
        ".github/workflows/",
        "Jenkinsfile",
        ".gitlab-ci.yml",
        "azure-pipelines.yml",
        "circleci/",
        "cloudbuild.yaml",
    ],
    "frontend": [
        "src/components/",
        "app/",
        "page.tsx",
        "layout.tsx",
        ".css",
        "styles/",
        "package.json",
    ],
    "database": [
        "migrations/",
        "prisma/",
        "models.py",
        "schema.sql",
        "db/",
        "database/",
    ],
    "auth": [
        "auth/",
        "lib/auth",
        "security/",
        "jwt",
        "oauth",
        "middleware.py",
    ],
}


# Domain-specific keywords for prompt detection
DOMAIN_KEYWORDS = {
    "docker": [
        "docker", "container", "image", "compose", "dockerfile",
        "buildkit", "layer", "registry", "multi-stage",
    ],
    "terraform": [
        "terraform", "tf", "hcl", "provider", "module", "state",
        "backend", "output", "variable", "resource",
    ],
    "kubernetes": [
        "kubernetes", "k8s", "pod", "deployment", "service",
        "ingress", "helm", "chart", "namespace", "rbac", "crd",
    ],
    "backend": [
        "api", "endpoint", "route", "handler", "controller",
        "service", "backend", "server", "rest", "graphql",
    ],
    "fastapi": [
        "fastapi", "pydantic", "dependency", "router", "asyncapi",
        "openapi", "swagger",
    ],
    "testing": [
        "test", "pytest", "mock", "fixture", "spec", "assert",
        "integration", "e2e", "unit test",
    ],
    "cicd": [
        "ci", "cd", "pipeline", "workflow", "github actions",
        "jenkins", "build", "deploy", "artifact",
    ],
    "frontend": [
        "frontend", "ui", "component", "react", "vue", "angular",
        "svelte", "tsx", "jsx", "stylesheet",
    ],
    "database": [
        "database", "db", "sql", "orm", "migration", "query",
        "prisma", "sequelize", "mongoose",
    ],
    "auth": [
        "auth", "authentication", "authorization", "jwt", "oauth",
        "session", "token", "password", "login", "permission",
    ],
}


# Domain to agent memory target mapping
DOMAIN_TO_AGENT_MAP = {
    "docker": ["docker-specialist"],
    "terraform": ["infra-specialist"],
    "kubernetes": ["infra-specialist"],
    "backend": ["backend-specialist"],
    "fastapi": ["backend-specialist"],
    "testing": ["backend-specialist"],
    "database": ["backend-specialist"],
    "auth": ["backend-specialist"],
    "cicd": ["infra-specialist"],
    "frontend": ["frontend-specialist"],
    "general": [],
}


def detect_domains_from_paths(paths: List[str]) -> List[str]:
    """Detect domains from a list of file paths.

    Args:
        paths: List of file paths to analyze

    Returns:
        List of detected domains (unique, with 'general' as fallback)
    """
    detected = set()

    for path in paths:
        path_lower = path.lower()
        for domain, patterns in DOMAIN_PATTERNS.items():
            for pattern in patterns:
                if pattern.lower() in path_lower:
                    detected.add(domain)
                    break

    # Return detected domains or ['general'] if none found
    return list(detected) if detected else ["general"]


def detect_domains_from_prompt(prompt: str) -> List[str]:
    """Detect domains from prompt text.

    Args:
        prompt: User prompt text to analyze

    Returns:
        List of detected domains (unique)
    """
    if not prompt:
        return []

    detected = set()
    prompt_lower = prompt.lower()

    for domain, keywords in DOMAIN_KEYWORDS.items():
        for keyword in keywords:
            if keyword.lower() in prompt_lower:
                detected.add(domain)
                break

    return list(detected)


def map_domain_to_agent(domain: str) -> List[str]:
    """Map a domain to its agent memory target(s).

    Args:
        domain: Domain name

    Returns:
        List of agent names that should receive learnings for this domain
    """
    return DOMAIN_TO_AGENT_MAP.get(domain, [])


def infer_active_domains(
    paths: Optional[List[str]] = None,
    prompt: Optional[str] = None,
) -> List[str]:
    """Infer active domains from combined context.

    Args:
        paths: Optional list of file paths to analyze
        prompt: Optional prompt text to analyze

    Returns:
        List of unique active domains (with 'general' as fallback)
    """
    detected = set()

    if paths:
        detected.update(detect_domains_from_paths(paths))

    if prompt:
        detected.update(detect_domains_from_prompt(prompt))

    # Return detected domains or ['general'] if none found
    return list(detected) if detected else ["general"]
