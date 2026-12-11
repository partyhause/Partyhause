"""Shared MCP tool schema fragments."""

APPROVAL_ID = {
    'type': 'string',
    'format': 'uuid',
    'description': (
        'One-time approval id for these exact arguments. Required only when '
        "the user's autonomy level is 'act_with_approval'."
    ),
}
