"""Incremental explanation extraction without exposing labels or template markup."""
class ExplanationSink:
    def __init__(self, callback):
        self.callback = callback
        self.raw = ''
        self.sent = ''

    def feed(self, text):
        self.raw += text
        start = self.raw.find('<explanation>')
        if start < 0:
            return
        content = self.raw[start + len('<explanation>'):]
        closing = '</explanation>'
        if closing in content:
            content = content.split(closing, 1)[0]
        else:
            for size in range(len(closing) - 1, 0, -1):
                if content.endswith(closing[:size]):
                    content = content[:-size]
                    break
        content = content.lstrip()
        if content.startswith(self.sent) and len(content) > len(self.sent):
            self.callback(content[len(self.sent):])
            self.sent = content
