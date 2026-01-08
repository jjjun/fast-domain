# Invoke Executor.execute() - Correct Usage Guide

## Issue Found

Your tests are calling `executor.execute([("sample-task", {})], [context])` which is **incorrect**.

The error occurs in `normalize()` at line 171:
```python
name, kwargs = task  # ValueError: not enough values to unpack (expected 2, got 1)
```

This happens because you're passing a **list** as the first argument, when invoke expects **variadic arguments**.

## Invoke's Executor.execute() Signature

From invoke's source code:

```python
def execute(
    self, *tasks: Union[str, Tuple[str, Dict[str, Any]], ParserContext]
) -> Dict["Task", "Result"]:
```

### Key Points:
- Uses `*tasks` (variadic positional arguments)
- Does NOT accept a context parameter
- Each task can be:
  - A string: `"task-name"`
  - A tuple: `("task-name", {kwargs_dict})`
  - A ParserContext object

## Correct Usage Examples

### Example 1: Single task, no arguments
```python
executor.execute("task-name")
```

### Example 2: Single task with kwargs
```python
executor.execute(("task-name", {"arg1": "value1", "arg2": "value2"}))
```

### Example 3: Multiple tasks
```python
executor.execute(
    "task1",
    ("task2", {"arg": "val"}),
    "task3"
)
```

## How normalize() Works

From invoke's source:

```python
def normalize(self, tasks: Tuple[Union[str, Tuple[str, Dict[str, Any]], ParserContext], ...]) -> List["Call"]:
    calls = []
    for task in tasks:
        if isinstance(task, str):
            name = task
            kwargs = {}
        elif isinstance(task, ParserContext):
            name = task.name
            kwargs = task.as_kwargs
        else:
            name, kwargs = task  # <-- This is where your error occurs!
        # ...
```

When you pass `[("sample-task", {})]` as the first argument:
- `tasks` becomes `([("sample-task", {})],)` (a tuple with one element: a list)
- The loop iterates over `tasks`, so `task = [("sample-task", {})]` (a list)
- `task` is not a string or ParserContext
- So it tries: `name, kwargs = [("sample-task", {})]`
- But you can't unpack a list of one tuple into two variables!

## Fix for Your Tests

### ❌ Wrong (Current Code):
```python
executor.execute([("sample-task", {})], [context])
```

### ✅ Correct:
```python
executor.execute(("sample-task", {}))
```

Or if no kwargs:
```python
executor.execute("sample-task")
```

## Context Handling

**Important:** Invoke's Executor does NOT take context as a parameter to `execute()`.

The Executor creates contexts internally based on:
1. The collection's configuration
2. The config passed to the Executor's constructor

From the source:
```python
context = call.make_context(config)
args = (context, *call.args)
result = call.task(*args, **call.kwargs)
```

The context is automatically created for each task execution.

## Updated Test Pattern

If you need to pass configuration to tasks:

```python
# Set up config
from invoke import Config, Collection, Task, Executor

config = Config()
config.tasks.some_option = "value"

# Create collection
collection = Collection()
collection.add_task(my_task, name="my-task")

# Create executor with config
executor = Executor(collection=collection, config=config)

# Execute (no context parameter!)
result = executor.execute(("my-task", {"arg": "value"}))
```

## Summary

**The fix for all your tests:**

Replace:
```python
executor.execute([("task-name", {})], [context])
```

With:
```python
executor.execute(("task-name", {}))
```

Or:
```python
executor.execute("task-name")  # if no kwargs needed
```

**No context parameter should be passed!**
