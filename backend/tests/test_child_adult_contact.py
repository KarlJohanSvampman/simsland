"""Small policy tests for ordinary child/adult contact."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from systems.child_adult_contact import allowed


def main():
    kid = {"id": "kid", "age_group": "child", "household_id": "h1",
           "relationships": {"parent": {"kinship": "parent"}}}
    parent = {"id": "parent", "age_group": "adult", "household_id": "h1"}
    neighbour = {"id": "neighbour", "age_group": "adult", "household_id": "h2"}
    assert allowed(kid, parent, {"characters": {}})
    assert not allowed(kid, neighbour, {"characters": {"kid": kid, "neighbour": neighbour}})

    kid["_temp_caretaker"] = {"host_id": "neighbour"}
    assert allowed(kid, neighbour, {"characters": {}})

    friend = {"id": "friend", "age_group": "child"}
    neighbour["dependents"] = ["friend"]
    kid["relationships"]["friend"] = {"interaction_count": 2}
    kid["_temp_caretaker"] = None
    assert allowed(kid, neighbour, {"characters": {"kid": kid, "neighbour": neighbour, "friend": friend}})
    print("child/adult contact policy passed")


if __name__ == "__main__":
    main()
