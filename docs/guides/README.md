# fast-domain Guides

This directory contains first-party guides for fast-domain features and extension points.

## Guide Index

### Getting Started

- [Architecture Vision](./architecture_vision.md)

### Core Features

- [Repository Pattern Guide](./repository_pattern_guide.md)
- [Async Support Guide](./async_support_guide.md)
- [Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)
- [Logging Guide](./logging_guide.md)
- [Config Hook Guide](./config_hook.md)

### Feature

- [Feature Guide](./feature/README.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)

### Assets

- [Assets Guide](./assets/README.md)
- [Assets Usage](./assets/usage.md)
- [Assets Configuration](./assets/configuration.md)
- [Assets API And Lifecycle](./assets/api_and_lifecycle.md)

### Arq / Redis

- [Arq Guides](./arq/README.md)
- [Arq Redis Pool Integration](./arq/arq_integration.md)
- [Redis Docker Automation](./arq/redis_docker.md)

### Decorators

- [Decorators Guide](./decorators/README.md)
- [list_endpoint](./decorators/list_endpoint.md)
- [read_endpoint](./decorators/read_endpoint.md)
- [create_endpoint](./decorators/create_endpoint.md)
- [update_endpoint](./decorators/update_endpoint.md)
- [delete_endpoint](./decorators/delete_endpoint.md)

### Authentication

- [Auth Guide](./auth/README.md)
- [Client Guide](./auth/client_guide.md)
- [Default User Creation](./auth/default_user_creation.md)
- [Implementation Check](./auth/implementation_check.md)

### Testing

- [Testing Guide](./testing/README.md)
- [Basic Testing](./testing/basic_testing.md)
- [Async Testing](./testing/async_testing.md)
- [Assets Testing](./testing/assets_testing.md)

## Recommended Reading Order

1. [Architecture Vision](./architecture_vision.md)
2. [Repository Pattern Guide](./repository_pattern_guide.md)
3. [Config Hook Guide](./config_hook.md)
4. **[Feature Declaration Guide](./feature/feature_declaration_guide.md)** - 新機能追加時の基盤
5. Feature-specific guides such as [Assets Guide](./assets/README.md) or [Decorators Guide](./decorators/README.md)
6. [Testing Guide](./testing/README.md) before writing tests

## Related repom Docs

- [repom Repository Guide](../../submod/repom/docs/guides/repository/README.md)
- [repom Session Patterns](../../submod/repom/docs/guides/repository/repository_session_patterns.md)
- [repom Testing Guide](../../submod/repom/docs/guides/testing/README.md)

## Directory Structure

```text
docs/guides/
|-- README.md
|-- architecture_vision.md
|-- async_support_guide.md
|-- config_hook.md
|-- lifecycle_hooks_guide.md
|-- logging_guide.md
|-- repository_pattern_guide.md
|-- assets/
|   |-- README.md
|   |-- usage.md
|   |-- configuration.md
|   `-- api_and_lifecycle.md
|-- arq/
|-- auth/
|-- decorators/
|-- feature/
|   |-- README.md
|   `-- feature_declaration_guide.md
`-- testing/
    |-- README.md
    |-- basic_testing.md
    |-- async_testing.md
    `-- assets_testing.md
```

Last updated: 2026-03-27
