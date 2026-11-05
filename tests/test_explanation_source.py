"""BND4 / EXPL1: a sentence is called Muse's explanation only when Muse wrote it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.lab import improve as imp
from opsr.lab import story_bundle as sb
from tests.improve_stubs import (StubDeps, StubMuse, idea_node, make_calibration,
                                 make_config, reply_text)

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"
NODE = shutil.which("node")
STOCK = "The crew keeps orders moving"
CODE_SENTENCE = "Best-sellers sit nearest packing, so most trips stay short."
MUSE_SENTENCE = "Best sellers sit nearest packing so trips stay short"


def _ideas_run(explanations):
    ideas = []
    for k, ex in enumerate(explanations):
        one = {"lever": "storage", "label": "idea %d" % k,
               "patch": {"rules": {"storage": idea_node(
                   "storage", "abc", {"split": [30 + k, 70 - k]})}}}
        if ex is not None:
            one["explanation"] = ex
        ideas.append(one)
    deps = StubDeps()
    deps.muse = StubMuse(rounds=[reply_text(ideas)])
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash), deps=deps)
    return result["rounds"][0]["ideas"], result


def test_idea_without_explanation_gets_a_code_sentence():
    got, _ = _ideas_run([None, MUSE_SENTENCE])
    ex = got[0]["explanation"]
    assert ex["source"] == "template"
    assert ex["en"] == CODE_SENTENCE
    assert STOCK not in ex["en"]


def test_idea_with_a_normal_explanation_keeps_muse_as_source():
    got, _ = _ideas_run([None, MUSE_SENTENCE])
    ex = got[1]["explanation"]
    assert ex["source"] == "muse"
    assert MUSE_SENTENCE in ex["en"]


def test_rejected_explanation_falls_back_to_the_code_sentence():
    got, _ = _ideas_run(["Cuts walking by 40 percent"])
    ex = got[0]["explanation"]
    assert ex["source"] == "template"
    assert ex["en"] == CODE_SENTENCE
    assert not any(ch.isdigit() for ch in ex["en"])


def test_source_reaches_the_bundle_funnel():
    _, result = _ideas_run([None, MUSE_SENTENCE])
    ids = [i["id"] for i in result["rounds"][0]["ideas"]]
    funnel = sb._funnel_of(result, "improved", make_config())
    by_id = {i["id"]: i for i in funnel["ideas"]}
    assert by_id[ids[0]]["explanation"]["source"] == "template"
    assert by_id[ids[1]]["explanation"]["source"] == "muse"
    # a sentence with digits is replaced by a code sentence and says so
    result["rounds"][0]["ideas"][1]["explanation"] = {"en": "Saves 5 hours", "source": "muse", "raw": ""}
    again = sb._funnel_of(result, "improved", make_config())
    assert {i["id"]: i for i in again["ideas"]}[ids[1]]["explanation"]["source"] == "template"


SCREEN3 = r"""
const fs=require('fs');
global.window=global; global.document={querySelector(){return null},querySelectorAll(){return[]},getElementById(){return null},addEventListener(){}};
global.setTimeout=function(){return 0};global.setInterval=function(){return 0};
eval(fs.readFileSync(process.argv[1],'utf8'));
const el={innerHTML:"",querySelector(){return null},querySelectorAll(){return[]},addEventListener(){}};
const idea=(id,ex)=>({id:id,round:1,verdict:"verified",title:{en:id},practice:{en:"p"},explanation:ex});
const b={diagnosis:{en:"d"},stage:"improved",numbers:{},options:[],funnel:{asked:true,header:{en:"h"},footer:{en:"f"},held_out:{en:"ho"},ideas:[
 idea("a",{en:"Muse's explanation: Best sellers near packing",source:"muse"}),
 idea("b",{en:"Orders are released in time.",source:"template"}),
 idea("c",{en:"Old bundle text"})]}};
OwnerResults.renderScreen3(el,{},b);
console.log(JSON.stringify(el.innerHTML.match(/<p>(Muse|What)[^<]*<\/p>/g)));
"""

COMPARE = r"""
const fs=require('fs');
const root={innerHTML:"",querySelector(){return null},querySelectorAll(){return[]},addEventListener(){}};
global.window=global; global.document={querySelector(){return null},querySelectorAll(){return[]},getElementById(){return root},addEventListener(){}};
global.setTimeout=function(){return 0};global.requestAnimationFrame=function(){return 0};
eval(fs.readFileSync(process.argv[1],'utf8').replace('global.FloorCompare = FloorCompare;','global.__cmp={S:S,foundHTML:foundHTML};'));
const C=global.__cmp;
const idea=(id,ex)=>({id:id,round:1,verdict:"verified",title:{en:id},practice:{en:"p"},explanation:ex});
C.S.storyId="A";
C.S.bundle={day:{label:{en:"Tue"}},numbers:{},runs:{new:null},recommended:"a",options:[],
 funnel:{asked:true,ideas:[idea("a",{en:"Best sellers",source:"muse"}),idea("b",{en:"Orders go out",source:"template"})]}};
console.log(JSON.stringify(C.foundHTML().match(/cmp-idea-why">[^<]*</g)));
"""


def _node(script, path):
    p = subprocess.run([NODE, "-e", script, str(path)], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_screen3_prefix_follows_the_source():
    got = _node(SCREEN3, OWNER / "owner_results.js")
    assert got[0] == "<p>Muse’s explanation: Best sellers near packing</p>"
    assert got[1] == "<p>What this change does: Orders are released in time.</p>"
    assert got[2] == "<p>What this change does: Old bundle text</p>"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_compare_idea_cards_prefix_follows_the_source():
    got = _node(COMPARE, OWNER / "compare.js")
    assert got == ['cmp-idea-why">Muse’s explanation: Best sellers<',
                   'cmp-idea-why">What this change does: Orders go out<']
