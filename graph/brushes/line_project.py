"""Line Project: Y Snap with a straight line from the press to the mouse."""
from .y_snap import YSnap


class LineProject(YSnap):
    ident = 'LINE_PROJECT'

    def update(self):
        self.line = (self.line or [self.op.mouse.copy()])[:1] + [self.op.mouse.copy()]
        self.make_preview()
