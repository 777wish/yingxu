"""Windows console entry, separate from the windowed bootloader."""
import sys
if __name__=='__main__':
    if sys.argv[1:2]==['--render-worker']:
        import draft_render
        sys.exit(draft_render.worker(*sys.argv[2:]) if len(sys.argv)==6 else 11)
    import agent_cli
    sys.exit(agent_cli.main(sys.argv[1:]))
