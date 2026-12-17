import json

def loads(raw):
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key]=value
        return result
    def constant(value):
        raise ValueError("Nonfinite JSON constant")
    try:
        return json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)
    except RecursionError:
        raise ValueError("JSON nesting too deep") from None
