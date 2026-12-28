"""Batch of local cue requests; a separate process releases model memory when done."""
import sys
import json

def opening(start,lead):
    # A newly imported concert can play before the longer outro scan finishes.
    sys.stdout.buffer.write(json.dumps(dict(opening=start,lead=lead)).encode('ascii')+b'\n')
    sys.stdout.buffer.flush()


if __name__=='__main__':
    from applause import detect
    for req in sys.stdin.buffer:
        try:
            task=json.loads(req)
            data=detect(task['path'],task['duration'],opening if task.get('early') else None)
            line=json.dumps(data)
        except Exception as e:
            line=json.dumps({'error':str(e)})
        sys.stdout.buffer.write(line.encode('ascii')+b'\n')
        sys.stdout.buffer.flush()
