#!/usr/bin/env python3
"""
Block Blast Automation Script
Captures screenshots, analyzes the game state, solves, and plays automatically.
"""

import subprocess
import json
import time
from pathlib import Path
from PIL import Image
import numpy as np
from dataclasses import dataclass, field
from typing import Optional
import itertools

# Configuration
SCREENSHOT_PATH = Path(__file__).parent / "current_screenshot.png"
RSD_HOST = "fdd9:1310:41bf::1"
RSD_PORT = 56794

@dataclass
class GameLayout:
    """Screen coordinates for game elements."""
    board_left: int = 0
    board_top: int = 0
    board_right: int = 0
    board_bottom: int = 0
    cell_size: int = 0
    piece_slot_y: int = 0
    piece_slot_centers: list = field(default_factory=list)

def take_screenshot(retries: int = 3) -> Path:
    """Capture a screenshot from the connected iPhone."""
    for attempt in range(retries):
        cmd = [
            "pymobiledevice3", "developer", "dvt", "screenshot",
            str(SCREENSHOT_PATH),
            "--rsd", RSD_HOST, str(RSD_PORT)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            return SCREENSHOT_PATH
        if attempt < retries - 1:
            print(f"   Screenshot attempt {attempt + 1} failed, retrying...")
            time.sleep(1)
    raise RuntimeError(f"Screenshot failed after {retries} attempts: {result.stderr}")

def rgb_to_hsv(r, g, b):
    """Convert RGB to HSV."""
    r, g, b = r / 255.0, g / 255.0, b / 255.0
    mx = max(r, g, b)
    mn = min(r, g, b)
    diff = mx - mn

    if mx == mn:
        h = 0
    elif mx == r:
        h = (60 * ((g - b) / diff) + 360) % 360
    elif mx == g:
        h = (60 * ((b - r) / diff) + 120) % 360
    else:
        h = (60 * ((r - g) / diff) + 240) % 360

    s = 0 if mx == 0 else (diff / mx) * 100
    v = mx * 100

    return h, s, v

def find_board_bounds(img: Image.Image) -> tuple[int, int, int, int]:
    """
    Find the game board bounds by detecting the dark rectangular area.
    Returns (left, top, right, bottom).
    """
    pixels = np.array(img)
    height, width = pixels.shape[:2]

    # The board is a dark rectangle in the center-upper portion of screen
    # Board background is dark blue ~RGB(33, 44, 82), brightness ~53

    center_x = width // 2

    # Scan vertically to find board top and bottom
    board_top = None
    board_bottom = None

    # Find top - look for transition to dark area
    for y in range(height // 6, height * 2 // 3):
        r, g, b = pixels[y, center_x, :3]
        brightness = (int(r) + int(g) + int(b)) / 3
        if brightness < 60:  # Dark area found
            board_top = y
            break

    # Find bottom - scan from middle down
    for y in range(height * 2 // 3, height // 3, -1):
        r, g, b = pixels[y, center_x, :3]
        brightness = (int(r) + int(g) + int(b)) / 3
        if brightness < 60:
            board_bottom = y
            break

    if board_top is None:
        board_top = int(height * 0.25)
    if board_bottom is None:
        board_bottom = int(height * 0.65)

    # Find left and right edges at middle of board
    mid_y = (board_top + board_bottom) // 2

    board_left = None
    board_right = None

    for x in range(50, width // 2):
        r, g, b = pixels[mid_y, x, :3]
        brightness = (int(r) + int(g) + int(b)) / 3
        if brightness < 60:
            board_left = x
            break

    for x in range(width - 50, width // 2, -1):
        r, g, b = pixels[mid_y, x, :3]
        brightness = (int(r) + int(g) + int(b)) / 3
        if brightness < 60:
            board_right = x
            break

    if board_left is None:
        board_left = int(width * 0.05)
    if board_right is None:
        board_right = int(width * 0.95)

    return board_left, board_top, board_right, board_bottom

def calibrate_layout(img: Image.Image) -> GameLayout:
    """Detect the game board and piece slot positions."""
    width, height = img.size

    layout = GameLayout()

    # Find board bounds
    layout.board_left, layout.board_top, layout.board_right, layout.board_bottom = find_board_bounds(img)

    # Calculate cell size (8x8 grid)
    board_width = layout.board_right - layout.board_left
    board_height = layout.board_bottom - layout.board_top
    layout.cell_size = min(board_width, board_height) // 8

    # Recalculate board bounds to be exactly 8 cells
    actual_board_size = layout.cell_size * 8
    center_x = (layout.board_left + layout.board_right) // 2
    center_y = (layout.board_top + layout.board_bottom) // 2

    layout.board_left = center_x - actual_board_size // 2
    layout.board_right = center_x + actual_board_size // 2
    layout.board_top = center_y - actual_board_size // 2
    layout.board_bottom = center_y + actual_board_size // 2

    # Piece slots are below the board
    # Based on precise analysis: pieces are around y=2000
    # Slot centers: 0=251, 1=556, 2=882
    layout.piece_slot_y = 2000  # Fixed Y position for piece slots

    # Three piece slots - from precise analysis
    layout.piece_slot_centers = [
        (251, layout.piece_slot_y),   # Slot 0 (leftmost)
        (556, layout.piece_slot_y),   # Slot 1 (center)
        (882, layout.piece_slot_y),   # Slot 2 (rightmost)
    ]

    return layout

def is_cell_filled(pixels: np.ndarray, x: int, y: int, sample_size: int = 5) -> bool:
    """
    Determine if a cell is filled based on color analysis.
    Empty cells are dark blue: RGB ~(33, 44, 82) brightness ~53
    Filled cells are colorful with brightness > 80
    """
    height, width = pixels.shape[:2]

    # Get sample region
    x1 = max(0, x - sample_size)
    x2 = min(width, x + sample_size)
    y1 = max(0, y - sample_size)
    y2 = min(height, y + sample_size)

    region = pixels[y1:y2, x1:x2, :3]

    # Calculate average color
    avg_color = np.mean(region, axis=(0, 1))
    r, g, b = avg_color

    # Calculate brightness
    brightness = (float(r) + float(g) + float(b)) / 3

    # Empty cells have brightness around 50-60 (dark blue ~RGB(33,44,82))
    # Filled cells have brightness > 80 (colorful blocks)
    # Use 70 as threshold to distinguish
    return brightness > 70

def detect_board_state(img: Image.Image, layout: GameLayout) -> list[list[bool]]:
    """
    Analyze the screenshot to determine which cells are filled.
    Returns 8x8 grid where True = filled, False = empty.
    """
    pixels = np.array(img)
    grid = [[False] * 8 for _ in range(8)]

    for row in range(8):
        for col in range(8):
            # Calculate center of this cell
            x = layout.board_left + int((col + 0.5) * layout.cell_size)
            y = layout.board_top + int((row + 0.5) * layout.cell_size)

            grid[row][col] = is_cell_filled(pixels, x, y, layout.cell_size // 8)

    return grid

def detect_piece_shape(pixels: np.ndarray, center_x: int, center_y: int,
                        search_radius: int, cell_size: int) -> Optional[list[list[bool]]]:
    """
    Detect a piece shape around the given center point.
    Returns the piece as a 2D boolean grid, or None if no piece found.
    """
    height, width = pixels.shape[:2]

    # Define search area
    x1 = max(0, center_x - search_radius)
    x2 = min(width, center_x + search_radius)
    y1 = max(0, center_y - search_radius)
    y2 = min(height, center_y + search_radius)

    # Create mask of filled pixels in this region
    region = pixels[y1:y2, x1:x2, :3]
    mask = np.zeros((region.shape[0], region.shape[1]), dtype=bool)

    # Check each pixel - use higher threshold to avoid noise
    for py in range(0, region.shape[0], 3):
        for px in range(0, region.shape[1], 3):
            r, g, b = region[py, px]
            brightness = (int(r) + int(g) + int(b)) / 3

            # Piece blocks are bright (brightness > 130) - raised threshold
            if brightness > 130:
                # Fill a small area around this point
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        ny, nx = py + dy, px + dx
                        if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1]:
                            mask[ny, nx] = True

    # Find bounding box of the piece
    if not np.any(mask):
        return None

    # Find the main cluster of pixels (filter out isolated noise)
    # Count pixels in each row and only include rows with significant content
    row_counts = np.sum(mask, axis=1)
    significant_rows = row_counts > 10  # At least 10 pixels in a row

    if not np.any(significant_rows):
        return None

    row_indices = np.where(significant_rows)[0]
    top = row_indices[0]
    bottom = row_indices[-1]

    # Similarly for columns
    col_counts = np.sum(mask[top:bottom+1, :], axis=0)
    significant_cols = col_counts > 5

    if not np.any(significant_cols):
        return None

    col_indices = np.where(significant_cols)[0]
    left = col_indices[0]
    right = col_indices[-1]

    piece_height = bottom - top + 1
    piece_width = right - left + 1

    # Sanity check - pieces shouldn't be too small or too large
    if piece_height < 20 or piece_width < 20:
        return None
    if piece_height > 200 or piece_width > 200:
        return None

    # Preview cell size is approximately 55-60 pixels
    preview_cell = 57

    grid_rows = max(1, min(5, round(piece_height / preview_cell)))
    grid_cols = max(1, min(5, round(piece_width / preview_cell)))

    # Create piece grid by dividing the bounding box into cells
    piece_grid = [[False] * grid_cols for _ in range(grid_rows)]

    cell_h = piece_height / grid_rows
    cell_w = piece_width / grid_cols

    for pr in range(grid_rows):
        for pc in range(grid_cols):
            # Define the cell boundaries
            cell_top = int(top + pr * cell_h)
            cell_bottom = int(top + (pr + 1) * cell_h)
            cell_left = int(left + pc * cell_w)
            cell_right = int(left + (pc + 1) * cell_w)

            # Count True pixels in this entire cell
            cell_region = mask[cell_top:cell_bottom, cell_left:cell_right]
            if cell_region.size > 0:
                # Cell is filled if more than 20% of it has True pixels
                fill_ratio = np.mean(cell_region)
                piece_grid[pr][pc] = fill_ratio > 0.15

    # Validate piece has at least one block
    if not any(any(row) for row in piece_grid):
        return None

    # Trim empty rows/columns from the piece
    piece_grid = trim_piece(piece_grid)

    return piece_grid

def trim_piece(piece: list[list[bool]]) -> list[list[bool]]:
    """Remove empty rows and columns from edges of piece."""
    if not piece or not piece[0]:
        return piece

    # Find non-empty rows
    non_empty_rows = [i for i, row in enumerate(piece) if any(row)]
    if not non_empty_rows:
        return [[False]]

    # Find non-empty columns
    non_empty_cols = []
    for col in range(len(piece[0])):
        if any(piece[row][col] for row in range(len(piece))):
            non_empty_cols.append(col)

    if not non_empty_cols:
        return [[False]]

    # Extract the trimmed piece
    min_row, max_row = non_empty_rows[0], non_empty_rows[-1]
    min_col, max_col = non_empty_cols[0], non_empty_cols[-1]

    trimmed = []
    for row in range(min_row, max_row + 1):
        trimmed.append([piece[row][col] for col in range(min_col, max_col + 1)])

    return trimmed

def detect_pieces(img: Image.Image, layout: GameLayout) -> list[Optional[list[list[bool]]]]:
    """Detect the three pieces shown at the bottom of the screen."""
    pixels = np.array(img)
    pieces = []

    # Use a larger search radius to capture entire pieces
    search_radius = 150  # Fixed radius that covers most piece sizes

    for slot_idx, (cx, cy) in enumerate(layout.piece_slot_centers):
        piece = detect_piece_shape(pixels, cx, cy, search_radius, layout.cell_size)
        pieces.append(piece)

    return pieces

# Solver implementation

def get_valid_positions(grid: list[list[bool]], piece: list[list[bool]]) -> list[tuple[int, int]]:
    """Get all valid positions where piece can be placed."""
    positions = []
    piece_rows = len(piece)
    piece_cols = len(piece[0]) if piece else 0

    for row in range(8 - piece_rows + 1):
        for col in range(8 - piece_cols + 1):
            if can_place(grid, piece, row, col):
                positions.append((row, col))

    return positions

def can_place(grid: list[list[bool]], piece: list[list[bool]], row: int, col: int) -> bool:
    """Check if piece can be placed at position."""
    for pr, piece_row in enumerate(piece):
        for pc, cell in enumerate(piece_row):
            if cell:
                gr, gc = row + pr, col + pc
                if gr >= 8 or gc >= 8 or grid[gr][gc]:
                    return False
    return True

def place_piece(grid: list[list[bool]], piece: list[list[bool]], row: int, col: int) -> list[list[bool]]:
    """Place piece on grid and return new grid."""
    new_grid = [r[:] for r in grid]
    for pr, piece_row in enumerate(piece):
        for pc, cell in enumerate(piece_row):
            if cell:
                new_grid[row + pr][col + pc] = True
    return new_grid

def clear_lines(grid: list[list[bool]]) -> tuple[list[list[bool]], int]:
    """Clear completed rows and columns."""
    full_rows = [i for i in range(8) if all(grid[i])]
    full_cols = [j for j in range(8) if all(grid[i][j] for i in range(8))]

    cleared = len(full_rows) + len(full_cols)

    if cleared == 0:
        return grid, 0

    new_grid = [r[:] for r in grid]
    for row in full_rows:
        for col in range(8):
            new_grid[row][col] = False
    for col in full_cols:
        for row in range(8):
            new_grid[row][col] = False

    return new_grid, cleared

def evaluate_board(grid: list[list[bool]]) -> int:
    """Score a board state (higher = better)."""
    score = 0

    # Count empty cells
    empty_count = sum(1 for row in grid for cell in row if not cell)
    score += empty_count * 10

    # Bonus for nearly complete rows/columns
    for i in range(8):
        row_filled = sum(1 for j in range(8) if grid[i][j])
        col_filled = sum(1 for j in range(8) if grid[j][i])
        if row_filled >= 6:
            score += (row_filled - 5) * 20
        if col_filled >= 6:
            score += (col_filled - 5) * 20

    return score

def solve(grid: list[list[bool]], pieces: list[list[list[bool]]]) -> Optional[list[tuple[int, list[list[bool]], int, int]]]:
    """Solve for the best placement order and positions. Returns partial solution if not all pieces fit."""
    valid_pieces = [(i, p) for i, p in enumerate(pieces) if p is not None]
    if not valid_pieces:
        return None

    best_solution = None
    best_score = float('-inf')

    # Try to place all pieces
    for perm in itertools.permutations(valid_pieces):
        solution = try_solve_order(grid, list(perm))
        if solution:
            final_grid = grid
            total_cleared = 0
            for _, piece, row, col in solution:
                final_grid = place_piece(final_grid, piece, row, col)
                final_grid, cleared = clear_lines(final_grid)
                total_cleared += cleared

            # Bonus for placing all pieces
            score = evaluate_board(final_grid) + total_cleared * 100 + len(solution) * 50
            if score > best_score:
                best_score = score
                best_solution = solution

    # If no full solution, try partial placements (place as many as possible)
    if best_solution is None:
        for perm in itertools.permutations(valid_pieces):
            solution = try_solve_partial(grid, list(perm))
            if solution:
                final_grid = grid
                total_cleared = 0
                for _, piece, row, col in solution:
                    final_grid = place_piece(final_grid, piece, row, col)
                    final_grid, cleared = clear_lines(final_grid)
                    total_cleared += cleared

                score = evaluate_board(final_grid) + total_cleared * 100 + len(solution) * 50
                if score > best_score:
                    best_score = score
                    best_solution = solution

    return best_solution

def try_solve_partial(grid: list[list[bool]], pieces: list[tuple[int, list[list[bool]]]]) -> list[tuple[int, list[list[bool]], int, int]]:
    """Place as many pieces as possible, skipping those that don't fit."""
    solution = []
    current_grid = grid

    for idx, piece in pieces:
        positions = get_valid_positions(current_grid, piece)
        if not positions:
            continue  # Skip this piece, try next

        # Find best position for this piece
        best_pos = None
        best_score = float('-inf')

        for row, col in positions:
            new_grid = place_piece(current_grid, piece, row, col)
            cleared_grid, cleared = clear_lines(new_grid)
            score = evaluate_board(cleared_grid) + cleared * 100
            if score > best_score:
                best_score = score
                best_pos = (row, col, cleared_grid)

        if best_pos:
            row, col, next_grid = best_pos
            solution.append((idx, piece, row, col))
            current_grid = next_grid

    return solution if solution else []

def try_solve_order(grid: list[list[bool]], pieces: list[tuple[int, list[list[bool]]]]) -> Optional[list[tuple[int, list[list[bool]], int, int]]]:
    """Try to solve with pieces in given order."""
    if not pieces:
        return []

    idx, piece = pieces[0]
    positions = get_valid_positions(grid, piece)

    if not positions:
        return None

    scored = []
    for row, col in positions:
        new_grid = place_piece(grid, piece, row, col)
        cleared_grid, cleared = clear_lines(new_grid)
        score = evaluate_board(cleared_grid) + cleared * 100
        scored.append((score, row, col, cleared_grid))

    scored.sort(reverse=True)

    for score, row, col, next_grid in scored[:5]:
        sub_solution = try_solve_order(next_grid, pieces[1:])
        if sub_solution is not None:
            return [(idx, piece, row, col)] + sub_solution

    return None

def print_grid(grid: list[list[bool]]):
    """Print grid for debugging."""
    for row in grid:
        print(''.join(['█' if c else '·' for c in row]))

def print_piece(piece: list[list[bool]]):
    """Print piece for debugging."""
    if piece:
        for row in piece:
            print(''.join(['█' if c else '·' for c in row]))
    else:
        print("(empty)")

class TouchController:
    """Controls touch input via direct WDA HTTP API."""

    WDA_URL = "http://localhost:8100"

    def __init__(self):
        self.session_id = None
        self.session_active = False

    def connect(self):
        """Create a WDA session directly."""
        import requests

        print("  Connecting to WDA...")

        # Create a new session
        response = requests.post(
            f"{self.WDA_URL}/session",
            json={"capabilities": {}}
        )

        if response.status_code == 200:
            data = response.json()
            self.session_id = data.get("sessionId") or data.get("value", {}).get("sessionId")
            self.session_active = True
            print(f"  Connected! Session: {self.session_id}")
        else:
            raise RuntimeError(f"Failed to create session: {response.text}")

    def disconnect(self):
        """Close WDA session."""
        if self.session_id:
            import requests
            requests.delete(f"{self.WDA_URL}/session/{self.session_id}")
            self.session_active = False

    def drag(self, from_x: int, from_y: int, to_x: int, to_y: int, duration_ms: int = 800):
        """Perform a drag gesture using WDA's touch API."""
        import requests

        if not self.session_active:
            self.connect()

        # WDA uses a different coordinate scale - need to convert from pixels to points
        # iPhone screen is typically 3x scale
        scale = 3.0
        fx, fy = from_x / scale, from_y / scale
        tx, ty = to_x / scale, to_y / scale

        # Use WDA's touchAndHold + drag endpoint
        # First approach: use /wda/dragfromtoforduration
        response = requests.post(
            f"{self.WDA_URL}/session/{self.session_id}/wda/dragfromtoforduration",
            json={
                "fromX": fx,
                "fromY": fy,
                "toX": tx,
                "toY": ty,
                "duration": duration_ms / 1000.0
            }
        )

        if response.status_code != 200:
            print(f"  Drag failed: {response.text}")
            # Try alternative: W3C actions
            self._drag_w3c(fx, fy, tx, ty, duration_ms)

    def _drag_w3c(self, from_x: float, from_y: float, to_x: float, to_y: float, duration_ms: int):
        """Fallback drag using W3C actions."""
        import requests

        actions = {
            "actions": [{
                "type": "pointer",
                "id": "finger1",
                "parameters": {"pointerType": "touch"},
                "actions": [
                    {"type": "pointerMove", "duration": 0, "x": int(from_x), "y": int(from_y)},
                    {"type": "pointerDown", "button": 0},
                    {"type": "pause", "duration": 100},
                    {"type": "pointerMove", "duration": duration_ms, "x": int(to_x), "y": int(to_y)},
                    {"type": "pointerUp", "button": 0}
                ]
            }]
        }

        response = requests.post(
            f"{self.WDA_URL}/session/{self.session_id}/actions",
            json=actions
        )

        if response.status_code != 200:
            print(f"  W3C drag also failed: {response.text}")

    def tap(self, x: int, y: int):
        """Perform a tap at the given coordinates."""
        import requests

        if not self.session_active:
            self.connect()

        scale = 3.0
        px, py = x / scale, y / scale

        response = requests.post(
            f"{self.WDA_URL}/session/{self.session_id}/wda/tap/0",
            json={"x": px, "y": py}
        )

        if response.status_code != 200:
            print(f"  Tap failed: {response.text}")

# Global touch controller instance
_touch_controller = None

def get_touch_controller() -> TouchController:
    """Get or create the touch controller."""
    global _touch_controller
    if _touch_controller is None:
        _touch_controller = TouchController()
        _touch_controller.connect()
    return _touch_controller

def send_drag(from_x: int, from_y: int, to_x: int, to_y: int):
    """
    Send a drag gesture from one point to another via WDA.
    """
    print(f"  [DRAG] ({from_x}, {from_y}) -> ({to_x}, {to_y})")

    try:
        controller = get_touch_controller()
        controller.drag(from_x, from_y, to_x, to_y)
        print("  [OK] Drag completed")
    except Exception as e:
        print(f"  [ERROR] Touch failed: {e}")
        print("  (Make sure WDA is running via Xcode - Cmd+U)")

def play_solution(layout: GameLayout, solution: list[tuple[int, list[list[bool]], int, int]]):
    """Execute the solution by dragging pieces to their positions."""
    for piece_idx, piece, target_row, target_col in solution:
        slot_x, slot_y = layout.piece_slot_centers[piece_idx]

        piece_rows = len(piece)
        piece_cols = len(piece[0]) if piece else 0

        # Target is the center of where the piece will land
        target_x = layout.board_left + int((target_col + piece_cols / 2) * layout.cell_size)
        target_y = layout.board_top + int((target_row + piece_rows / 2) * layout.cell_size)

        print(f"\nStep: Place piece {piece_idx} at row={target_row}, col={target_col}")
        print_piece(piece)

        send_drag(slot_x, slot_y, target_x, target_y)
        time.sleep(0.3)

def main():
    print("Block Blast Automation")
    print("=" * 50)

    # Take screenshot
    print("\n1. Taking screenshot...")
    screenshot_path = take_screenshot()
    print(f"   Saved to {screenshot_path}")

    # Load and analyze
    print("\n2. Analyzing game state...")
    img = Image.open(screenshot_path)
    print(f"   Image size: {img.size}")

    # Calibrate layout
    layout = calibrate_layout(img)
    print(f"   Board: ({layout.board_left}, {layout.board_top}) to ({layout.board_right}, {layout.board_bottom})")
    print(f"   Cell size: {layout.cell_size}")

    # Detect board state
    print("\n3. Detecting board state...")
    grid = detect_board_state(img, layout)
    print("   Current board:")
    print_grid(grid)

    filled_count = sum(1 for row in grid for cell in row if cell)
    print(f"   Filled cells: {filled_count}/64")

    # Detect pieces
    print("\n4. Detecting pieces...")
    pieces = detect_pieces(img, layout)
    for i, piece in enumerate(pieces):
        print(f"\n   Piece {i}:")
        print_piece(piece)

    # Solve
    print("\n5. Solving...")
    solution = solve(grid, pieces)

    if solution:
        print("\n   Solution found!")
        for step_idx, (piece_idx, piece, row, col) in enumerate(solution):
            print(f"   Step {step_idx + 1}: Place piece {piece_idx} at ({row}, {col})")

        print("\n6. Executing solution...")
        play_solution(layout, solution)
        print("\nDone! All pieces placed.")
    else:
        print("\n   No solution found - pieces may not fit!")

def run_continuous(delay_between_moves: float = 1.0, max_rounds: int = 100):
    """Run automation continuously until game over or max rounds reached."""
    print("Block Blast Continuous Automation")
    print("=" * 50)
    print(f"Running up to {max_rounds} rounds...")
    print("Press Ctrl+C to stop\n")

    for round_num in range(1, max_rounds + 1):
        try:
            print(f"\n{'='*50}")
            print(f"ROUND {round_num}")
            print(f"{'='*50}")

            # Take screenshot
            print("\n1. Taking screenshot...")
            screenshot_path = take_screenshot()

            # Load and analyze
            print("2. Analyzing game state...")
            img = Image.open(screenshot_path)

            # Calibrate layout
            layout = calibrate_layout(img)

            # Detect board state
            print("3. Detecting board...")
            grid = detect_board_state(img, layout)
            filled_count = sum(1 for row in grid for cell in row if cell)
            print(f"   Filled: {filled_count}/64")

            # Detect pieces
            print("4. Detecting pieces...")
            pieces = detect_pieces(img, layout)
            valid_pieces = sum(1 for p in pieces if p is not None)
            print(f"   Found: {valid_pieces} pieces")

            if valid_pieces == 0:
                print("\n   No pieces detected - waiting for new pieces...")
                time.sleep(delay_between_moves * 2)
                continue

            # Solve
            print("5. Solving...")
            solution = solve(grid, pieces)

            if solution:
                print(f"   Found solution with {len(solution)} moves")

                print("6. Executing...")
                play_solution(layout, solution)

                print(f"\n   Round {round_num} complete!")
                time.sleep(delay_between_moves)
            else:
                print("\n   No valid placements found!")
                print("   Game might be over or pieces don't fit.")
                # Check if board is very full
                if filled_count > 55:
                    print("   Board is nearly full - game likely over.")
                    break
                time.sleep(delay_between_moves * 2)

        except KeyboardInterrupt:
            print("\n\nStopped by user.")
            break
        except Exception as e:
            print(f"\n   Error: {e}")
            time.sleep(delay_between_moves)

    print("\n" + "=" * 50)
    print("Automation finished!")

    # Cleanup
    global _touch_controller
    if _touch_controller:
        _touch_controller.disconnect()

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--loop":
        delay = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
        run_continuous(delay_between_moves=delay)
    else:
        main()
