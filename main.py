"""
main.py — CLI Entry Point

Usage:
  python main.py --input video.mp4 --instruction "cut the boring parts" --output edited.mp4
  python main.py --input video.mp4 --instruction "..." --export-xml premiere
  python main.py --input video.mp4 --instruction "..." --dry-run   # print plan only, no render
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from video_analyzer import analyze_video
from intent_engine import parse_instruction
from edit_executor import execute_plan
from xml_exporter import export_fcpxml


def main() -> None:
    parser = argparse.ArgumentParser(
        description="vidai — Agentic Video Editor CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --input raw.mp4 --instruction "remove silences and add fade transitions"
  python main.py --input raw.mp4 --instruction "tighten it up" --output tight.mp4
  python main.py --input raw.mp4 --instruction "rough cut" --export-xml premiere
  python main.py --input raw.mp4 --instruction "anything" --dry-run
        """,
    )
    parser.add_argument("--input", required=True, help="Path to input video file")
    parser.add_argument("--instruction", required=True, help="Natural language editing instruction")
    parser.add_argument("--output", default="output.mp4", help="Output video path (default: output.mp4)")
    parser.add_argument(
        "--export-xml",
        choices=["premiere", "resolve"],
        default=None,
        help="Also export an FCPXML file (importable in Premiere & Resolve)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the edit plan without rendering",
    )
    parser.add_argument(
        "--save-context",
        metavar="PATH",
        default=None,
        help="Save the VideoContext JSON to a file (useful for debugging)",
    )
    parser.add_argument(
        "--load-context",
        metavar="PATH",
        default=None,
        help="Load a pre-computed VideoContext JSON (skips analysis step)",
    )
    args = parser.parse_args()

    input_path = str(Path(args.input).resolve())
    if not Path(input_path).exists():
        print(f"✗ Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    t_start = time.time()

    # ------------------------------------------------------------------ #
    # Step 1: Analyze video                                                #
    # ------------------------------------------------------------------ #
    if args.load_context:
        print("[1/4] Loading pre-computed video context...")
        from models import VideoContext
        with open(args.load_context) as f:
            context = VideoContext.model_validate_json(f.read())
        print(f"      Duration: {context.duration_seconds:.1f}s | Scenes: {len(context.scenes)} | Transcript segments: {len(context.transcript)}")
    else:
        print("[1/4] Analyzing video...")
        context = analyze_video(input_path)
        print(f"      Duration: {context.duration_seconds:.1f}s | FPS: {context.fps} | Scenes: {len(context.scenes)}")
        print(f"      Transcript segments: {len(context.transcript)} | Silences: {len(context.silence_ranges)}")

    if args.save_context:
        with open(args.save_context, "w") as f:
            f.write(context.model_dump_json(indent=2))
        print(f"      Context saved → {args.save_context}")

    # ------------------------------------------------------------------ #
    # Step 2: Parse instruction → EditPlan                                 #
    # ------------------------------------------------------------------ #
    print("\n[2/4] Parsing instruction with LLM...")
    print(f'      Instruction: "{args.instruction}"')
    plan = parse_instruction(args.instruction, context)

    print(f"\n  ┌─ Edit Plan ({'DRY RUN — no render' if args.dry_run else 'will execute'}) ─────")
    print(f"  │ Operations: {len(plan.operations)}")
    for op in plan.operations:
        print(f"  │   → {op.model_dump()}")
    print(f"  │")
    print(f"  │ Reasoning:")
    for line in plan.reasoning.split(". "):
        if line.strip():
            print(f"  │   {line.strip()}.")
    print(f"  └──────────────────────────────────────────────────────────")

    if args.dry_run:
        print("\n✓ Dry run complete. No video was rendered.")
        return

    # ------------------------------------------------------------------ #
    # Step 3: Execute plan                                                 #
    # ------------------------------------------------------------------ #
    print("\n[3/4] Executing edits via FFmpeg...")
    output = execute_plan(plan, input_path, args.output, context)

    # ------------------------------------------------------------------ #
    # Step 4: Export XML (optional)                                        #
    # ------------------------------------------------------------------ #
    if args.export_xml:
        print(f"\n[4/4] Exporting FCPXML ({args.export_xml})...")
        xml_out = args.output.replace(".mp4", ".fcpxml")
        export_fcpxml(plan, input_path, xml_out)
    else:
        print("\n[4/4] Skipping XML export (pass --export-xml premiere to enable)")

    elapsed = time.time() - t_start
    print(f"\n✓ Done in {elapsed:.1f}s → {output}")
    if args.export_xml:
        print(f"  FCPXML → {args.output.replace('.mp4', '.fcpxml')}")


if __name__ == "__main__":
    main()
