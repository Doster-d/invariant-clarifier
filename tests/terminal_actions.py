"""Drive terminal actions shared by the CLI and application tests."""

from textual.pilot import Pilot


async def click_button(pilot: Pilot[None], selector: str) -> None:
    """Wait for the button handler before reading the screen or service state."""
    hit = await pilot.click(selector)
    assert hit, f'Click missed {selector}'
    # The click queues Button.Pressed after the pilot starts its own wait.
    await pilot.pause()
