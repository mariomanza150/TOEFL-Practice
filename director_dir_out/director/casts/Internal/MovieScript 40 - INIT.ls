global gQuestWrong, gQuestOrder, gLevel, gqnum, gqtype, gfilenum, gnumAnswers, gpromptstart, gpromptend, goffsets, gcat, gsfldname, ganswloc, gqbuffer, gnum, gChoice, gWLinecnt, gWLine, gcorrectcount, gCorrectanswer, guseranswer, gCorrectChoiceText, gUserChoiceText, gcorrecthlp, gindex, gnumWrong

on startMovie
end

on prepmovie
  set the visible of sprite 1 to 1
  set ganswloc to 0
  set gQuestWrong to [0, 0]
  set gQuestOrder to [0, 0]
  set gnumWrong to 0
end

on fetchQuestion
  set n2 to gLevel * 5
  set n1 to n2 - 4
  set ldx1 to value(char n1 to n2 of field "lvdx")
  set ldx1 to ldx1 + gqnum
  set n2 to ldx1 * 5
  set n1 to n2 - 4
  set ldx2 to value(char n1 to n2 of field "qudx")
  set lsfilenum to 1 + (ldx2 / 2400)
  set ldx2 to ldx2 mod 2400
  set n1 to (ldx2 * 10) + 1
  set gsfldname to "sp" & string(lsfilenum)
  set gqtype to value(char n1 to n1 of field gsfldname)
  set n1 to n1 + 1
  set gCorrectanswer to value(char n1 to n1 of field gsfldname)
  set n1 to n1 + 1
  set gfilenum to value(char n1 to n1 + 1 of field gsfldname)
  set n1 to n1 + 2
  set gnumAnswers to value(char n1 to n1 of field gsfldname)
  set n1 to n1 + 1
  set gpromptstart to 1 + value(char n1 to n1 + 4 of field gsfldname)
  set n1 to n1 + 5
  set gpromptend to value(char n1 to n1 + 4 of field gsfldname)
  set n1 to n1 + 5
  set lcatsize to value(char n1 to n1 + 1 of field gsfldname)
  set n1 to n1 + 2
  set lchlpsize to value(char n1 to n1 + 1 of field gsfldname)
  set n1 to n1 + 2
  set ganswloc to n1
  set guseranswer to value(char n1 to n1 of field gsfldname)
  set n1 to n1 + 1
  set n2 to n1 + (gnumAnswers * 10) - 1
  set goffsets to char n1 to n2 of field gsfldname
  set lfldname to "t" & string(gfilenum)
  set gqbuffer to char gpromptstart to gpromptend of field lfldname
  set n1 to gpromptend + 1
  set n2 to gpromptend + lcatsize
  set gcat to EMPTY
  if n2 >= n1 then
    set gcat to char n1 to n2 of field lfldname
  end if
  set n1 to n2 + 1
  set n2 to n1 - 1 + lchlpsize
  set gcorrecthlp to EMPTY
  if n2 >= n1 then
    set gcorrecthlp to char n1 to n2 of field lfldname
  end if
end

on setUnderline
  set n1 to 1
  set the textStyle of member "onstage" to "plain"
  set gCorrectChoiceText to "* * Unknown * *"
  set gUserChoiceText to "* * Unknown * *"
  repeat with lcount = 1 to gnumAnswers
    set ls to 1 + value(char n1 to n1 + 4 of goffsets)
    set n1 to n1 + 5
    set le to value(char n1 to n1 + 4 of goffsets)
    if lcount = guseranswer then
      set gUserChoiceText to char ls to le of gqbuffer
    end if
    if lcount = gCorrectanswer then
      set gCorrectChoiceText to char ls to le of gqbuffer
    end if
    set the textStyle of char ls to le of member "onstage" to "underline"
    set n1 to n1 + 5
  end repeat
end

on nextquest
  set gChoice to -1
  set gnum to gnum + 1
  if gnum > 20 then
    set gnum to gnum - 1
    go("quit")
  else
    RandomizeQ()
    set the visible of sprite 21 to 0
    set the visible of sprite 22 to 0
    updateStage()
    set the rect of sprite 22 to rect(0, 0, 0, 0)
    set the rect of sprite 21 to rect(0, 0, 0, 0)
    go("fetch")
  end if
end

on nextreview
  set gindex to gindex + 1
  if gindex > gnumWrong then
    go("Quit")
  else
    set gnum to getaProp(gQuestWrong, gindex)
    set gqnum to getaProp(gQuestOrder, gnum)
    fetchQuestion()
    go("fetch2")
  end if
end

on RandomizeQ
  global gqnum
  set t to "0"
  repeat while t = "0"
    set t to item random(20) of field "ListNum"
  end repeat
  set gqnum to value(t)
  put "0" into item gqnum of field "ListNum"
end

on KeepScore
  global lcat1
  set guseranswer to gChoice
  set lst to string(gChoice)
  put lst into char ganswloc of field gsfldname
  add(gQuestOrder, gqnum)
  if gCorrectanswer = guseranswer then
    set gcorrectcount to gcorrectcount + 1
  else
    add(gQuestWrong, gnum)
    set lcat to gcat
    put "                   " after lcat
    set lcat1 to char 1 to 15 of lcat
    if field "WrongCats" contains lcat1 then
    else
      set gWLinecnt to gWLinecnt + 1
      if gWLinecnt > 3 then
        set gWLinecnt to 0
        set gWLine to gWLine + 1
      end if
      put lcat1 after line gWLine of field "WrongCats"
    end if
  end if
end
